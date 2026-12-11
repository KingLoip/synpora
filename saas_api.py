import os, sqlite3, hashlib, hmac, secrets, json, time, threading, contextvars
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlparse

DB_URL = os.getenv("DATABASE_URL","").strip() or os.getenv("POSTGRES_URL","").strip()
JWT_SECRET = os.getenv("SYNPORA_JWT_SECRET","").strip()
DB_PATH = os.getenv("SYNPORA_SQLITE_PATH","/tmp/synpora.db")
_REQUEST_CONNECTIONS = contextvars.ContextVar("synpora_request_db_connections", default=None)
# PostgreSQL schema migrations are process-stable. Run idempotent DDL once per
# schema and configured database per worker, not on every API request. A failed
# migration is never cached, so the next request can retry it.
_POSTGRES_SCHEMA_READY = set()
_POSTGRES_SCHEMA_LOCK = threading.Lock()

def _ensure_postgres_schema_once(conn, schema_name, statements):
    if not conn.is_postgres:
        return False
    schema_key=(DB_URL or "<configured-postgres>", str(schema_name))
    if schema_key in _POSTGRES_SCHEMA_READY:
        return True
    with _POSTGRES_SCHEMA_LOCK:
        if schema_key in _POSTGRES_SCHEMA_READY:
            return True
        for statement in statements:
            conn.execute(statement)
        _POSTGRES_SCHEMA_READY.add(schema_key)
    return True


def _provider_request_json(url, headers=None, timeout=5, attempts=3, data=None, method=None):
    """Fetch bounded JSON with retries for transient provider failures only.

    Authentication/validation 4xx responses are not retried. Secrets, response
    bodies, and URLs are never included in retry diagnostics.
    """
    import urllib.request
    import urllib.error

    max_attempts=max(1,min(int(attempts),3))
    request_headers=dict(headers or {"User-Agent":"SYNPORA/1.3.0","Accept":"application/json"})
    for attempt in range(max_attempts):
        req=urllib.request.Request(url,data=data,headers=request_headers,method=method)
        try:
            with urllib.request.urlopen(req,timeout=timeout) as response:
                raw=json.loads(response.read(262145).decode("utf-8"))
            if len(json.dumps(raw))>262144:
                raise ValueError("Provider response is too large")
            return raw
        except urllib.error.HTTPError as exc:
            retryable=exc.code in (429,500,502,503,504)
            if not retryable or attempt+1>=max_attempts:
                raise
            if exc.code == 429:
                retry_after=exc.headers.get("Retry-After") if exc.headers else None
                if not retry_after:
                    raise
                try:
                    delay=max(0.0,float(retry_after))
                except (TypeError,ValueError):
                    try:
                        from datetime import datetime, timezone
                        from email.utils import parsedate_to_datetime
                        retry_at=parsedate_to_datetime(retry_after)
                        if retry_at.tzinfo is None:
                            retry_at=retry_at.replace(tzinfo=timezone.utc)
                        delay=max(0.0,(retry_at-datetime.now(timezone.utc)).total_seconds())
                    except (TypeError,ValueError,OverflowError):
                        raise exc
                if delay>timeout:
                    raise
                time.sleep(delay)
                continue
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError):
            if attempt+1>=max_attempts:
                raise
        time.sleep(0.25*(attempt+1))
    raise RuntimeError("Provider retry budget exhausted")


def _provider_error_label(exc):
    """Return a diagnostic class/status without exposing provider response data."""
    code=getattr(exc,"code",None)
    if isinstance(code,int):
        return "HTTP %d" % code
    reason=getattr(exc,"reason",None)
    if reason is not None:
        return type(reason).__name__
    return type(exc).__name__

def _email_provider_settings():
    """Resolve email provider configuration without exposing secret values."""
    selected=os.getenv("SYNPORA_EMAIL_PROVIDER","auto").strip().lower() or "auto"
    resend_key=os.getenv("SYNPORA_RESEND_API_KEY","").strip() or os.getenv("RESEND_API_KEY","").strip()
    sender=os.getenv("SYNPORA_EMAIL_FROM","").strip() or os.getenv("SYNPORA_SMTP_FROM","").strip()
    public_url=os.getenv("SYNPORA_PUBLIC_URL","").strip().rstrip("/")
    smtp_host=os.getenv("SYNPORA_SMTP_HOST","").strip()
    smtp_username=os.getenv("SYNPORA_SMTP_USERNAME","").strip()
    smtp_password=os.getenv("SYNPORA_SMTP_PASSWORD","")
    try: smtp_port=int(os.getenv("SYNPORA_SMTP_PORT","587"))
    except (TypeError,ValueError): smtp_port=0
    smtp_configured=bool(smtp_host and smtp_username and smtp_password and sender and 1<=smtp_port<=65535 and public_url.startswith("https://"))
    resend_configured=bool(resend_key and sender and public_url.startswith("https://"))
    if selected not in ("auto","resend","smtp"): selected="invalid"
    if selected=="resend": provider="resend"; configured=resend_configured
    elif selected=="smtp": provider="smtp"; configured=smtp_configured
    elif selected=="auto" and resend_configured: provider="resend"; configured=True
    elif selected=="auto" and smtp_configured: provider="smtp"; configured=True
    else: provider=selected if selected!="auto" else "resend"; configured=False
    return {"provider":provider,"configured":configured,"resend_configured":resend_configured,
            "smtp_configured":smtp_configured,"resend_key":resend_key,"sender":sender,
            "public_url":public_url,"smtp_host":smtp_host,"smtp_username":smtp_username,
            "smtp_password":smtp_password,"smtp_port":smtp_port}


def _resend_api_request(method,path,api_key,payload=None,timeout=8):
    """Call Resend over HTTPS and keep provider response details out of logs."""
    import urllib.request, urllib.error
    data=json.dumps(payload).encode("utf-8") if payload is not None else None
    req=urllib.request.Request("https://api.resend.com"+path,data=data,method=method,
        headers={"Authorization":"Bearer "+api_key,"Accept":"application/json",
                 "Content-Type":"application/json","User-Agent":"SYNPORA/1.3"})
    try:
        with urllib.request.urlopen(req,timeout=timeout) as response:
            raw=response.read(65537)
            if len(raw)>65536: raise RuntimeError("Email provider response too large")
            return json.loads(raw.decode("utf-8")) if raw else {}
    except urllib.error.HTTPError as exc:
        raise RuntimeError("Email provider HTTP %d" % exc.code) from None


def _send_resend_email(api_key,sender,recipient,subject,body,timeout=10):
    result=_resend_api_request("POST","/emails",api_key,
        {"from":sender,"to":[recipient],"subject":subject,"text":body},timeout=timeout)
    if not isinstance(result,dict) or not result.get("id"):
        raise RuntimeError("Email provider did not confirm message acceptance")
    return {"email_id":result["id"]}



def _is_fresh_public_gpu_observation(meta, max_age_seconds=900):
    """Keep a fresh public provider quote ahead of the optional keyed fallback."""
    import math

    if not isinstance(meta, dict):
        return False
    provider = str(meta.get("provider", ""))
    if not (provider.startswith("Zarobit") or provider.startswith("Lium")):
        return False
    try:
        age = float(meta.get("age_seconds"))
    except (TypeError, ValueError):
        return False
    return (
        meta.get("source") == "external"
        and meta.get("valid", False) is True
        and math.isfinite(age)
        and -60 <= age <= max_age_seconds
    )


def _lium_l40s_price_observation(raw, now, max_age_seconds=900):
    """Return a fresh median from Lium's timestamped, currently rentable nodes feed.

    The feed timestamp gates the whole snapshot. Only explicit L40S nodes with a
    finite positive per-GPU hourly ask and no explicit zero-availability flag count.
    Reference prices and stale snapshots are never promoted to live observations.
    """
    import math
    from datetime import datetime, timezone

    if not isinstance(raw, dict) or not isinstance(raw.get("nodes"), list):
        return None
    generated_at = raw.get("generated_at")
    if not isinstance(generated_at, str) or not generated_at:
        return None
    try:
        parsed = datetime.fromisoformat(generated_at.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        observed_at = parsed.timestamp()
    except (TypeError, ValueError, OverflowError):
        return None
    age_seconds = float(now) - observed_at
    if not math.isfinite(age_seconds) or age_seconds < -60 or age_seconds > max_age_seconds:
        return None

    prices = []
    for node in raw["nodes"]:
        if not isinstance(node, dict):
            continue
        model = str(node.get("gpu_model") or "").upper()
        if "L40S" not in model:
            continue
        # The primary Zarobit source is on-demand. Do not mix reclaimable spot
        # listings or rows with unknown pricing tier into that comparable median.
        tier = str(node.get("tier") or "").strip().lower()
        if tier not in ("secure", "on_demand", "ondemand"):
            continue
        available = node.get("available_gpu_count")
        if available is not None:
            try:
                available_count = float(available)
            except (TypeError, ValueError):
                continue
            if not math.isfinite(available_count) or available_count <= 0:
                continue
        try:
            price = float(node.get("price_per_gpu_hour"))
        except (TypeError, ValueError):
            continue
        if math.isfinite(price) and price > 0:
            prices.append(price)

    if not prices:
        return None
    prices.sort()
    middle = len(prices) // 2
    median = prices[middle] if len(prices) % 2 else (prices[middle - 1] + prices[middle]) / 2
    return {
        "price_usd_per_gpu_hour": median,
        "observed_at": observed_at,
        "age_seconds": round(age_seconds, 1),
        "offer_count": len(prices),
    }


def _track_connection(conn):
    active=_REQUEST_CONNECTIONS.get()
    if active is not None:
        active.append(conn)
    return conn

class _CompatRow(dict):
    """Mapping row with SQLite-compatible integer indexing for legacy query code."""
    def __getitem__(self, key):
        if isinstance(key, int):
            return tuple(self.values())[key]
        return super().__getitem__(key)

def _compat_dict_row(cursor):
    from psycopg.rows import dict_row
    make_dict=dict_row(cursor)
    def make_row(values):
        return _CompatRow(make_dict(values))
    return make_row

class _DBCompat:
    def __init__(self, conn, postgres=False):
        self._conn=conn
        self.is_postgres=postgres
        self._closed=False
    def execute(self, sql, params=None):
        if self.is_postgres and "?" in sql:
            sql=sql.replace("?", "%s")
        return self._conn.execute(sql, params or ())
    def executescript(self, sql):
        if self.is_postgres:
            for stmt in sql.split(";"):
                stmt=stmt.strip()
                if stmt: self._conn.execute(stmt)
        else:
            return self._conn.executescript(sql)
    def commit(self):
        return self._conn.commit()
    @contextmanager
    def transaction(self):
        if self.is_postgres:
            with self._conn.transaction():
                yield
        else:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                yield
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise
    def close(self):
        if self._closed:
            return None
        self._closed=True
        return self._conn.close()

def _database_required():
    # Railway deployments must fail closed rather than silently using ephemeral SQLite.
    return os.getenv("SYNPORA_REQUIRE_DATABASE","0")=="1" or bool(os.getenv("RAILWAY_ENVIRONMENT","").strip())

def _conn():
    if DB_URL:
        try:
            import psycopg
            # Preserve both named lookups and legacy integer indexing across drivers.
            wrapped=_DBCompat(psycopg.connect(DB_URL, autocommit=True, row_factory=_compat_dict_row), postgres=True)
            return _track_connection(wrapped)
        except Exception as e:
            if _database_required():
                raise RuntimeError("PostgreSQL connection required but unavailable") from e
    elif _database_required():
        raise RuntimeError("DATABASE_URL is required; SQLite fallback is disabled in production")
    conn=sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory=sqlite3.Row
    return _track_connection(_DBCompat(conn, postgres=False))

def init_db():
    c=_conn()
    if c.is_postgres:
        _ensure_postgres_schema_once(c,"base",[
            """CREATE TABLE IF NOT EXISTS synpora_saas_users(id TEXT PRIMARY KEY,email TEXT UNIQUE NOT NULL,password_hash TEXT NOT NULL,created_at DOUBLE PRECISION NOT NULL,email_verified BOOLEAN NOT NULL DEFAULT FALSE,token_version INTEGER NOT NULL DEFAULT 0)""",
            """ALTER TABLE synpora_saas_users ADD COLUMN IF NOT EXISTS email_verified BOOLEAN NOT NULL DEFAULT FALSE""",
            """ALTER TABLE synpora_saas_users ADD COLUMN IF NOT EXISTS token_version INTEGER NOT NULL DEFAULT 0""",
            """CREATE TABLE IF NOT EXISTS synpora_saas_farms(id TEXT PRIMARY KEY,user_id TEXT NOT NULL,name TEXT NOT NULL,created_at DOUBLE PRECISION NOT NULL)""",
            """CREATE TABLE IF NOT EXISTS synpora_saas_assets(id TEXT PRIMARY KEY,farm_id TEXT NOT NULL,name TEXT NOT NULL,kind TEXT NOT NULL,power_kw DOUBLE PRECISION DEFAULT 0,created_at DOUBLE PRECISION NOT NULL)""",
            """CREATE TABLE IF NOT EXISTS synpora_auth_tokens(id TEXT PRIMARY KEY,user_id TEXT NOT NULL,token_hash TEXT UNIQUE NOT NULL,purpose TEXT NOT NULL,expires_at DOUBLE PRECISION NOT NULL,created_at DOUBLE PRECISION NOT NULL,consumed_at DOUBLE PRECISION)""",
            """CREATE TABLE IF NOT EXISTS synpora_auth_rate_limits(rate_key TEXT PRIMARY KEY,window_start DOUBLE PRECISION NOT NULL,failures INTEGER NOT NULL,locked_until DOUBLE PRECISION NOT NULL)""",
            "CREATE INDEX IF NOT EXISTS idx_synpora_auth_rate_limits_window ON synpora_auth_rate_limits(window_start)",
            "CREATE INDEX IF NOT EXISTS idx_synpora_auth_tokens_expiry ON synpora_auth_tokens(expires_at)",
        ])
    else:
        c.executescript("""CREATE TABLE IF NOT EXISTS synpora_saas_users(id TEXT PRIMARY KEY,email TEXT UNIQUE NOT NULL,password_hash TEXT NOT NULL,created_at REAL NOT NULL,email_verified INTEGER NOT NULL DEFAULT 0,token_version INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS synpora_saas_farms(id TEXT PRIMARY KEY,user_id TEXT NOT NULL,name TEXT NOT NULL,created_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS synpora_saas_assets(id TEXT PRIMARY KEY,farm_id TEXT NOT NULL,name TEXT NOT NULL,kind TEXT NOT NULL,power_kw REAL DEFAULT 0,created_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS synpora_auth_tokens(id TEXT PRIMARY KEY,user_id TEXT NOT NULL,token_hash TEXT UNIQUE NOT NULL,purpose TEXT NOT NULL,expires_at REAL NOT NULL,created_at REAL NOT NULL,consumed_at REAL);
CREATE TABLE IF NOT EXISTS synpora_auth_rate_limits(rate_key TEXT PRIMARY KEY,window_start REAL NOT NULL,failures INTEGER NOT NULL,locked_until REAL NOT NULL);
CREATE INDEX IF NOT EXISTS idx_synpora_auth_rate_limits_window ON synpora_auth_rate_limits(window_start);
CREATE INDEX IF NOT EXISTS idx_synpora_auth_tokens_expiry ON synpora_auth_tokens(expires_at);""")
        try:
            c.execute("ALTER TABLE synpora_saas_users ADD COLUMN email_verified INTEGER NOT NULL DEFAULT 0")
        except Exception:
            pass  # Existing SQLite installations already have the column.
        try:
            c.execute("ALTER TABLE synpora_saas_users ADD COLUMN token_version INTEGER NOT NULL DEFAULT 0")
        except Exception:
            pass  # Existing SQLite installations already have the column.
        c.commit()
    return c

def _hash(pw,salt=None):
    salt=salt or secrets.token_hex(16)
    return salt+"$"+hashlib.pbkdf2_hmac("sha256",pw.encode(),bytes.fromhex(salt),210000).hex()
def _verify(pw,stored):
    try:
        salt,_=stored.split("$",1); return hmac.compare_digest(_hash(pw,salt),stored)
    except Exception: return False
def _token(uid,version=0):
    if not JWT_SECRET:
        raise RuntimeError("SYNPORA_JWT_SECRET is required")
    import base64
    body=json.dumps({"uid":uid,"ver":int(version),"iat":int(time.time()),"exp":int(time.time())+86400},separators=(",",":")).encode()
    b=base64.urlsafe_b64encode(body).decode().rstrip("=")
    sig=hmac.new(JWT_SECRET.encode(),b.encode(),hashlib.sha256).hexdigest()
    return b+"."+sig
def _token_version(token):
    if not _uid(token): return None
    import base64
    try:
        body=token.split(".",1)[0]
        raw=base64.urlsafe_b64decode(body+"="*((4-len(body)%4)%4))
        claims=json.loads(raw)
        version=claims.get("ver",0)
        if isinstance(version,bool) or not isinstance(version,int) or version<0: return None
        return version
    except Exception:
        return None

def _uid(token):
    if not JWT_SECRET: return None
    import base64
    try:
        b,sig=token.split(".",1)
        if not hmac.compare_digest(sig,hmac.new(JWT_SECRET.encode(),b.encode(),hashlib.sha256).hexdigest()): return None
        raw=base64.urlsafe_b64decode(b+"="*((4-len(b)%4)%4)); d=json.loads(raw)
        if not isinstance(d,dict):
            return None
        uid=d.get("uid")
        exp=d.get("exp")
        # Reject malformed or ambiguous claims instead of accepting any truthy identifier.
        if not isinstance(uid,str) or not uid or len(uid)>128:
            return None
        if isinstance(exp,bool) or not isinstance(exp,(int,float)) or not __import__("math").isfinite(exp):
            return None
        return uid if exp>time.time() else None
    except Exception: return None

def _vastai_l40s_offers(api_key, get_json, post_json):
    """Read-only Vast.ai offer search with a documented POST filter fallback.

    The GET endpoint remains the preferred path. Some deployments reject the GET
    query with HTTP 400, so retry with the documented filter-object POST endpoint.
    This helper never creates, updates, or terminates an instance.
    """
    import json
    import urllib.parse
    import urllib.error

    headers={
        "User-Agent":"SYNPORA/1.3.0",
        "Accept":"application/json",
        "Authorization":"Bearer "+api_key,
    }

    def offers_from(raw):
        offers=raw if isinstance(raw,list) else (
            raw.get("offers",raw.get("bundles",raw.get("results",[])))
            if isinstance(raw,dict) else []
        )
        return offers if isinstance(offers,list) else []

    def has_usable_l40s_price(offers):
        # A non-empty search response is not enough: broad or stale API filters can
        # return unrelated GPUs or offers without a usable hourly price. Only short-
        # circuit the fallback chain when at least one L40S price can be consumed.
        import math
        for offer in offers if isinstance(offers, list) else []:
            if not isinstance(offer, dict):
                continue
            gpu_name = str(offer.get("gpu_name", offer.get("gpu_name_display", ""))).upper()
            if "L40S" not in gpu_name:
                continue
            # GET responses are locally re-checked too: don't let an explicitly
            # non-rentable or spot/bid offer suppress the documented POST fallback.
            if offer.get("rentable") is False:
                continue
            offer_type = str(offer.get("type", offer.get("pricing_type", "ondemand"))).lower().replace("-", "_")
            if offer_type not in ("ondemand", "on_demand", "hourly"):
                continue
            try:
                hourly = float(offer.get("dph_total", offer.get("dph")))
                count = max(1, int(offer.get("num_gpus", offer.get("gpu_count", 1)) or 1))
            except (TypeError, ValueError, OverflowError):
                continue
            if math.isfinite(hourly) and hourly > 0 and math.isfinite(hourly / count) and hourly / count > 0:
                return True
        return False

    for gpu_name in ("NVIDIA_L40S","L40S"):
        query=urllib.parse.urlencode({"q":json.dumps({
            "gpu_name":gpu_name,
            "type":"ondemand",
            "rentable":{"eq":True},
        })})
        url="https://cloud.vast.ai/api/v0/bundles/?"+query
        try:
            offers=offers_from(get_json(url,headers=headers,ttl_seconds=300))
            if has_usable_l40s_price(offers):
                return offers
        except urllib.error.HTTPError as exc:
            if exc.code != 400:
                raise

    # Vast.ai's documented filter-object form supports POST to /api/v0/bundles/.
    # Include only on-demand, currently rentable offers and filter the model locally too.
    query={
        "gpu_name":{"in":["NVIDIA_L40S","NVIDIA L40S","L40S"]},
        "type":"ondemand",
        "rentable":{"eq":True},
        "limit":100,
    }
    raw=post_json(
        "https://console.vast.ai/api/v0/bundles/",
        query,
        headers=headers,
        ttl_seconds=300,
    )
    return offers_from(raw)


def _select_btc_network_proxy(hashrate, difficulty, sources):
    """Use only genuinely live hashrate for high-frequency BTC features.

    Daily backfilled Mempool buckets are useful historical context, but repeating
    them across intraday snapshots creates false high-frequency observations.
    Prefer a complete difficulty proxy when the hashrate series is backfilled or
    mixed; otherwise disable the exogenous structural candidates.
    """
    import math

    def complete_positive_series(values):
        if not isinstance(values, (list, tuple)) or not values:
            return False
        try:
            return all(
                value is not None and math.isfinite(float(value)) and float(value) > 0
                for value in values
            )
        except (TypeError, ValueError, OverflowError):
            return False

    live_source_aligned = (
        isinstance(sources, (list, tuple))
        and isinstance(hashrate, (list, tuple))
        and len(sources) == len(hashrate)
        and all(source == "network_hashrate" for source in sources)
    )
    if complete_positive_series(hashrate) and live_source_aligned:
        return list(hashrate), "network_hashrate"

    if complete_positive_series(difficulty):
        return list(difficulty), "btc_difficulty_proxy"

    if complete_positive_series(hashrate):
        return None, "non_live_hashrate_excluded"
    return None, "unavailable"


def _install_models_route_guard(app):
    """Fail closed on both legacy model-registry endpoints until the registry is trusted.

    The packaged registry is process-local, unvalidated, non-persistent, and has
    no tenant boundary. The legacy registration route also lacks authorization.
    Neither endpoint may expose or mutate model state until a durable, validated
    registry contract and tenant-safe authorization are implemented.
    """
    from fastapi import HTTPException

    def unavailable():
        raise HTTPException(
            status_code=503,
            detail={
                "code": "model_registry_unavailable",
                "message": "The model registry is temporarily unavailable.",
            },
        )

    @app.get("/api/v1/models")
    def models_registry_unavailable():
        unavailable()

    @app.post("/api/v1/models/register")
    def models_registration_unavailable():
        unavailable()

    # FastAPI matches routes in order. Put each controlled response ahead of
    # its legacy packaged route, including the unauthenticated registration route.
    guarded_endpoints = {
        models_registry_unavailable,
        models_registration_unavailable,
    }
    routes = list(app.router.routes)
    guarded = [
        route for route in routes
        if getattr(route, "endpoint", None) in guarded_endpoints
    ]
    if guarded:
        remaining = [route for route in routes if route not in guarded]
        for path in ("/api/v1/models", "/api/v1/models/register"):
            path_guarded = [
                route for route in guarded if getattr(route, "path", None) == path
            ]
            if not path_guarded:
                continue
            index = next(
                (i for i, route in enumerate(remaining)
                 if getattr(route, "path", None) == path),
                len(remaining),
            )
            remaining[index:index] = path_guarded
        app.router.routes = remaining
    return app

def install(app):
    from fastapi import BackgroundTasks, Header, HTTPException
    from pydantic import BaseModel
    routes_before=list(app.router.routes)
    original_route_ids={id(r) for r in routes_before}
    if _database_required() and len(JWT_SECRET)<32:
        raise RuntimeError("SYNPORA_JWT_SECRET must contain at least 32 characters in production")
    startup_connection=init_db()
    startup_connection.close()

    # Close every database connection created while handling an HTTP request.
    # A per-request list is shared with synchronous FastAPI handlers through ContextVar
    # propagation, preventing slow connection leaks under repeated API traffic.
    @app.middleware("http")
    async def close_request_database_connections(request, call_next):
        opened=[]
        token=_REQUEST_CONNECTIONS.set(opened)
        try:
            return await call_next(request)
        finally:
            for connection in reversed(opened):
                try:
                    connection.close()
                except Exception:
                    pass
            _REQUEST_CONNECTIONS.reset(token)

    # Best-effort per-account login throttling. This is process-local and intentionally
    # does not log emails, passwords, tokens, or client-supplied forwarding headers.
    _login_limit_lock=threading.Lock()
    _login_failures={}
    _LOGIN_WINDOW_SECONDS=900
    _LOGIN_MAX_FAILURES=5
    _LOGIN_LOCKOUT_SECONDS=300
    _rate_cleanup_bucket=-1

    def _shared_login_state(key, action, now=None, window_seconds=None, max_attempts=None, lockout_seconds=None):
        # Database-backed limits are shared by all app replicas; keys are SHA-256 digests,
        # never raw email addresses. Row locking serializes concurrent updates.
        now=time.time() if now is None else now
        window_seconds=_LOGIN_WINDOW_SECONDS if window_seconds is None else window_seconds
        max_attempts=_LOGIN_MAX_FAILURES if max_attempts is None else max_attempts
        lockout_seconds=_LOGIN_LOCKOUT_SECONDS if lockout_seconds is None else lockout_seconds
        # Retention cleanup is run once per five-minute bucket even if the first
        # request arrives several seconds after the boundary.
        cleanup_bucket=int(now//300)
        do_cleanup=False
        nonlocal _rate_cleanup_bucket
        with _login_limit_lock:
            if cleanup_bucket>_rate_cleanup_bucket:
                _rate_cleanup_bucket=cleanup_bucket
                do_cleanup=True
        c=init_db()
        try:
            with c.transaction():
                c.execute("INSERT INTO synpora_auth_rate_limits(rate_key,window_start,failures,locked_until) VALUES(?,?,0,0) ON CONFLICT(rate_key) DO NOTHING",(key,now))
                sql="SELECT window_start,failures,locked_until FROM synpora_auth_rate_limits WHERE rate_key=?"
                if c.is_postgres: sql+=" FOR UPDATE"
                row=c.execute(sql,(key,)).fetchone()
                start=float(row["window_start"]); failures=int(row["failures"]); locked=float(row["locked_until"])
                if now-start>=window_seconds:
                    start=now; failures=0; locked=0.0
                allowed=now>=locked and failures<max_attempts
                if action=="attempt":
                    # Atomically reserve an attempt inside this row-locked transaction;
                    # concurrent requests cannot all pass the same remaining slot.
                    if allowed:
                        failures+=1
                        if failures>=max_attempts: locked=now+lockout_seconds
                elif action=="failed":
                    failures+=1
                    if failures>=max_attempts: locked=now+lockout_seconds
                elif action=="success":
                    failures=0; locked=0.0; start=now
                c.execute("UPDATE synpora_auth_rate_limits SET window_start=?,failures=?,locked_until=? WHERE rate_key=?",(start,failures,locked,key))
                # Opportunistically prune expired limiter rows so random-email abuse cannot
                # grow this table without bound. Indexed cleanup runs once per five-minute bucket.
                if do_cleanup:
                    c.execute("DELETE FROM synpora_auth_rate_limits WHERE window_start<? AND locked_until<?",(now-7200,now))
            return allowed
        finally:
            c.close()

    def _login_allowed(key, now=None):
        now=time.time() if now is None else now
        with _login_limit_lock:
            state=_login_failures.get(key,{"attempts":[],"locked_until":0.0})
            state["attempts"]=[t for t in state["attempts"] if now-t < _LOGIN_WINDOW_SECONDS]
            _login_failures[key]=state
            local_allowed=now>=state["locked_until"] and len(state["attempts"])<_LOGIN_MAX_FAILURES
        return local_allowed and _shared_login_state(key,"attempt",now)

    def _email_action_allowed(email,purpose):
        key=hashlib.sha256((purpose+":"+email).encode("utf-8")).hexdigest()
        now=time.time()
        # Consume one of the hourly slots atomically; no check-then-increment race.
        return _shared_login_state(key,"attempt",now,3600,3,3600)

    def _login_failed(key, now=None):
        now=time.time() if now is None else now
        # Shared counter was reserved atomically before password verification;
        # only update the process-local cache here to avoid double-counting.
        with _login_limit_lock:
            state=_login_failures.get(key,{"attempts":[],"locked_until":0.0})
            state["attempts"]=[t for t in state["attempts"] if now-t < _LOGIN_WINDOW_SECONDS]
            state["attempts"].append(now)
            if len(state["attempts"]) >= _LOGIN_MAX_FAILURES:
                state["locked_until"]=now+_LOGIN_LOCKOUT_SECONDS
            _login_failures[key]=state
            if len(_login_failures)>10000:
                cutoff=now-_LOGIN_WINDOW_SECONDS
                for old_key,old_state in list(_login_failures.items()):
                    if old_state.get("locked_until",0)<=now and not any(t>=cutoff for t in old_state.get("attempts",[])):
                        _login_failures.pop(old_key,None)

    @app.get("/api/v1/system/status")
    def status():
        configured=bool(DB_URL)
        return {"service":"synpora","version":"1.2.0","database":{"type":"postgresql" if configured else "sqlite_fallback","configured":configured},"security":{"jwt_configured":bool(JWT_SECRET)},"hardware_write":False,"autonomous_control":False,"mode":"recommendation_only"}

    class OptimizeIn(BaseModel):
        energy_kwh: float=10
        energy_cost_eur_kwh: float=0.05
        facility_overhead_kw: float=0.0
        btc_facility_overhead_kw: float=0.0
        gpu_facility_overhead_kw: float=0.0
        battery_round_trip_efficiency: float=0.90
        battery_degradation_eur_kwh: float=0.015
        grid_export_fee_eur_kwh: float=0.0
        ai_value_eur_kwh: float=0.0
        gpu_hourly_usd: float=1.09
        gpu_power_kw: float=0.35
        gpu_utilization: float=0.70
        gpu_platform_fee: float=0.15
        battery_value_eur_kwh: float=0.071
        grid_value_eur_kwh: float=0.055
        samples: int=500
        seed: int=42
        risk_aversion: float=0.75
        btc_hashprice_usd_ph_day: float=39.64
        eur_usd: float=1.1205
        asic_efficiency_j_th: float=20.0
        btc_device_power_kw: float=3.5
        battery_power_kw: float=100.0
        battery_charge_efficiency: float=0.95
        battery_discharge_efficiency: float=0.95
        uptime: float=0.98
        gpu_uptime: float=0.98
        pool_fee: float=0.02

    @app.get("/api/v1/market/live")
    def live_market():
        ext=_external_market()
        now=time.time()
        quality=_market_quality(ext,now)
        fields=quality["fields"]
        return {
            "btc_price_usd":ext.get("btcPrice"),
            "btc_hashprice_usd_ph_day":ext.get("hashpriceUsd") if ext.get("hashpriceUsd") is not None else 38.75,
            "btc_difficulty":ext.get("difficulty"),
            "network_hashrate_eh":ext.get("networkHashrate"),
            "eur_usd":fields["eur_usd"]["value"],
            "austria_spot_eur_kwh":fields["austria_spot_eur_kwh"]["value"],
              "site_energy_cost_eur_kwh":fields["site_energy_cost_eur_kwh"]["value"],
            "gpu":{"model":"L40S","hourly_usd":fields["gpu_l40s_usd_hour"]["value"],
                   "power_kw":ext.get("gpuPowerKw",0.35),"utilization":ext.get("gpuUtilization",0.70),
                   "platform_fee":ext.get("gpuPlatformFee",0.15),
                   "source":fields["gpu_l40s_usd_hour"].get("provider","pricing reference"),
                   "age_seconds":fields["gpu_l40s_usd_hour"].get("age_seconds")},
            "sources":sorted(set(["Startmining API (best effort)"]+
                [fields[k].get("provider") for k in (
                    "btc_price_usd","btc_hashprice_usd_ph_day","btc_difficulty","network_hashrate_eh",
                    "gpu_l40s_usd_hour","eur_usd","austria_spot_eur_kwh","site_energy_cost_eur_kwh")
                 if fields[k]["source"]=="external" and fields[k].get("provider")]+
                (["Configured external market feed"] if ext.get("_configuredFeedAccepted") else []))),
            "data_quality":{"btc":"live_external" if fields["btc_price_usd"]["available"] else "missing",
                "hashprice":"live_external" if fields["btc_hashprice_usd_ph_day"]["source"]=="external" else "fallback",
                "gpu":fields["gpu_l40s_usd_hour"]["source"],"energy":fields["austria_spot_eur_kwh"]["source"],
                "site_energy":fields["site_energy_cost_eur_kwh"]["source"],
                "overall":quality["status"],"details":quality},
            "snapshot_freshness":_market_snapshot_freshness(init_db(),now),
            "timestamp":now
        }

    @app.post("/api/v1/market/collect")
    def collect_market(x_market_token:str|None=Header(default=None,alias="X-SYNPORA-MARKET-TOKEN")):
        require_market_admin(x_market_token)
        ext=_external_market()
        now=time.time()
        ext_quality=_market_quality(ext,now)
        fields=ext_quality["fields"]
        # Only globally applicable feeds gate collection success. Regional energy prices are optional.
        all_critical_external=all(fields[k]["source"]=="external" for k in
            ("btc_hashprice_usd_ph_day","gpu_l40s_usd_hour","eur_usd"))
        snap={"timestamp":now,
              "btc_price_usd":ext.get("btcPrice"),
              "btc_hashprice_usd_ph_day":fields["btc_hashprice_usd_ph_day"]["value"],
              "btc_difficulty":ext.get("difficulty"),
              "network_hashrate_eh":ext.get("networkHashrate"),
              "network_hashrate_history":ext.get("networkHashrateHistory",[]),
              "network_hashrate_history_source":"Mempool.space live network hashrate API" if ext.get("networkHashrateHistory") else None,
              "eur_usd":fields["eur_usd"]["value"],
              "austria_spot_eur_kwh":fields["austria_spot_eur_kwh"]["value"],
              "site_energy_cost_eur_kwh":fields["site_energy_cost_eur_kwh"]["value"],
              "gpu_l40s_usd_hour":fields["gpu_l40s_usd_hour"]["value"],
              "gpu_l40s_power_kw":ext.get("gpuPowerKw",0.35),
              "gpu_utilization":ext.get("gpuUtilization",0.70),
              "gpu_platform_fee":ext.get("gpuPlatformFee",0.15),
              "source":"multi_provider_market_collection" if all_critical_external else "mixed_provider_market_collection",
              "providers":sorted(set([fields[k].get("provider") for k in
                  ("btc_price_usd","btc_hashprice_usd_ph_day","btc_difficulty","network_hashrate_eh",
                   "gpu_l40s_usd_hour","eur_usd","austria_spot_eur_kwh","site_energy_cost_eur_kwh")
                  if fields[k]["source"]=="external" and fields[k].get("provider")])),
              "data_quality":ext_quality}
        c=init_db()
        _ensure_market_table(c)
        values=(secrets.token_hex(12),snap["timestamp"],json.dumps(snap),
                snap["btc_price_usd"],snap["btc_hashprice_usd_ph_day"],snap["btc_difficulty"],snap["network_hashrate_eh"],
                snap["eur_usd"],snap["gpu_l40s_usd_hour"],snap["gpu_l40s_power_kw"],snap["gpu_utilization"],
                snap["gpu_platform_fee"],snap["austria_spot_eur_kwh"])
        c.execute("""INSERT INTO market_snapshots
            (id,ts,payload,btc_price_usd,btc_hashprice_usd_ph_day,btc_difficulty,network_hashrate_eh,eur_usd,
             gpu_l40s_usd_hour,gpu_l40s_power_kw,gpu_utilization,gpu_platform_fee,austria_spot_eur_kwh)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",values)
        try: c.commit()
        except Exception: pass
        return snap

    @app.post("/api/v1/farms/{farm_id}/optimize")
    def optimize(farm_id:str,x:OptimizeIn,authorization:str|None=Header(default=None)):
        _validate_numeric_inputs(x)
        uid=user(authorization); c=init_db()
        ok=c.execute("SELECT 1 FROM synpora_saas_farms WHERE id=? AND user_id=?",(farm_id,uid)).fetchone()
        if not ok: raise HTTPException(404,"Farm not found")
        # Hashprice is USD per PH/s/day. With J/TH efficiency, revenue per kWh
        # is hashprice / (efficiency × 24 × EUR/USD). Pool fee is applied once.
        # Uptime scales both operating revenue and energy consumption.
        # Negative site tariffs remain signed and are never clamped.
        energy_cost=float(x.energy_cost_eur_kwh)
        btc_uptime=max(0.0,min(1.0,float(x.uptime)))
        gpu_uptime=max(0.0,min(1.0,float(x.gpu_uptime)))
        btc_gross=(x.btc_hashprice_usd_ph_day/max(x.eur_usd,0.01))/(max(x.asic_efficiency_j_th,0.01)*24)
        btc_gross*=(1-max(0.0,min(0.99,x.pool_fee)))
        btc_overhead=max(0.0,x.btc_facility_overhead_kw)+max(0.0,x.facility_overhead_kw)
        btc_device_power=max(x.btc_device_power_kw,0.01)
        btc_value=btc_gross*(btc_device_power/(btc_device_power+btc_overhead)) if btc_overhead else btc_gross
        gpu_power=max(x.gpu_power_kw,0.01)
        gpu_gross=((max(0.0,x.gpu_hourly_usd)/max(x.eur_usd,0.01))*max(0.0,min(1.0,x.gpu_utilization))*(1-max(0.0,min(0.99,x.gpu_platform_fee))))/gpu_power
        gpu_overhead=max(0.0,x.gpu_facility_overhead_kw)+max(0.0,x.facility_overhead_kw)
        ai_value=gpu_gross*(gpu_power/(gpu_power+gpu_overhead)) if gpu_overhead else gpu_gross
        battery_value=max(0.0,x.battery_value_eur_kwh*max(0.01,min(1.0,x.battery_round_trip_efficiency))-max(0.0,x.battery_degradation_eur_kwh))
        grid_value=max(0.0,x.grid_value_eur_kwh-max(0.0,x.grid_export_fee_eur_kwh))
        options=[
          {"option":"AI Compute","value_eur_kwh":gpu_uptime*(ai_value-energy_cost),"gross_value_eur_kwh":gpu_uptime*ai_value,"energy_cost_eur_kwh":gpu_uptime*energy_cost,"source":"gpu_market_reference"},
          {"option":"BTC Mining","value_eur_kwh":btc_uptime*(btc_value-energy_cost),"gross_value_eur_kwh":btc_uptime*btc_value,"energy_cost_eur_kwh":btc_uptime*energy_cost,"source":"hashprice_reference"},
          {"option":"Battery","value_eur_kwh":battery_value,"gross_value_eur_kwh":x.battery_value_eur_kwh,"energy_cost_eur_kwh":0.0,"source":"farm_model"},
          {"option":"Grid","value_eur_kwh":grid_value,"gross_value_eur_kwh":x.grid_value_eur_kwh,"energy_cost_eur_kwh":0.0,"source":"energy_model"}
        ]
        options.sort(key=lambda z:z["value_eur_kwh"],reverse=True)
        best=options[0]
        gross=best["gross_value_eur_kwh"]*x.energy_kwh
        cost=best["energy_cost_eur_kwh"]*x.energy_kwh
        spread=(best["value_eur_kwh"]-options[1]["value_eur_kwh"]) / max(best["value_eur_kwh"],0.0001)
        confidence=max(0.55,min(0.97,0.72+0.22*spread))
        learned_confidence=None
        calibrated_confidence=None
        try:
            _ensure_learning_tables(c)
            lr=c.execute("SELECT actual_value,predicted_value FROM decision_ledger WHERE farm_id=? AND chosen=? AND status='settled' AND actual_value IS NOT NULL ORDER BY ts DESC LIMIT 50",(farm_id,best["option"])).fetchall()
            if len(lr)>=5:
                mae=sum(abs(float(r[0])-float(r[1])) for r in lr)/len(lr)
                hit=sum(1 for r in lr if float(r[0])>=float(r[1]))/len(lr)
                learned_confidence=max(0.50,min(0.98,0.45+0.40*hit+0.15*(1/(1+mae*10))))
                confidence=round((confidence+learned_confidence)/2,2)
        except Exception:
            pass
        risk={"AI Compute":"market_price_and_utilization","BTC Mining":"hashprice_and_difficulty","Battery":"cycle_and_tariff_assumptions","Grid":"spot_price_volatility"}[best["option"]]
        try:
            calibrated_confidence=_calibrated_confidence(c,farm_id,best["option"],confidence)
            confidence=round((confidence+calibrated_confidence)/2,2)
        except Exception:
            pass
        try:
            series_key="gpu" if best["option"]=="AI Compute" else ("btc" if best["option"]=="BTC Mining" else "energy")
            forecast_confidence=_ensemble_confidence(c,series_key)
            confidence=round(min(confidence,forecast_confidence) if forecast_confidence<0.65 else confidence,2)
        except Exception:
            forecast_confidence=0.55
        score_factors={"economics":round(max(0.0,min(1.0,best["value_eur_kwh"]/max(best["value_eur_kwh"]+best["energy_cost_eur_kwh"],0.0001))),3),"margin":round(min(1,max(0,spread*2)),3),"forecast":round(forecast_confidence,3),"learning":round(learned_confidence if learned_confidence is not None else 0.55,3)}
        decision_score=round(100*(0.45*score_factors["economics"]+0.20*score_factors["margin"]+0.20*score_factors["forecast"]+0.15*score_factors["learning"]),1)
        margin=round(best["value_eur_kwh"]-options[1]["value_eur_kwh"],5) if len(options)>1 else 0
        explanation={"primary_reason":"highest modeled net value per kWh","value_margin_eur_kwh":margin,"confidence_driver":"forecast_and_historical_learning","risk_driver":risk,"fallback_option":options[1]["option"] if len(options)>1 else None}
        try:
            c.execute("INSERT INTO decision_ledger (id,farm_id,ts,chosen,predicted_value,confidence,status,energy_cost_eur_kwh) VALUES (?,?,?,?,?,?,?,?)",(str(__import__("uuid").uuid4()),farm_id,time.time(),best["option"],best["value_eur_kwh"],confidence,"open",best["energy_cost_eur_kwh"]))
            c.commit()
        except Exception:
            pass
        return {"farm_id":farm_id,"energy_kwh":x.energy_kwh,"best":best,"alternatives":options[1:],"explanation":explanation,"decision_score":decision_score,"score_factors":score_factors,
                "gross_value_eur":round(gross,2),"energy_cost_eur":round(cost,2),
                "net_value_eur":round(gross-cost,2),"confidence":round(confidence,2),"risk":risk,"learned_confidence":learned_confidence,"calibrated_confidence":calibrated_confidence,
                "market":{"btc_hashprice_usd_ph_day":x.btc_hashprice_usd_ph_day,"eur_usd":x.eur_usd,"gpu_hourly_usd":x.gpu_hourly_usd,"gpu_power_kw":x.gpu_power_kw,"gpu_utilization":x.gpu_utilization,"gpu_platform_fee":x.gpu_platform_fee,"btc_uptime":btc_uptime,"gpu_uptime":gpu_uptime,"pool_fee":x.pool_fee},
                "mode":"recommendation_only","hardware_write":False}

    class CashflowEvidenceIn(BaseModel):
        decision_id: str
        period_start: str
        period_end: str
        energy_kwh: float
        energy_cost_total_eur: float
        realized_revenue_eur: float
        other_operating_costs_eur: float = 0.0
        energy_meter_reference: str
        revenue_statement_reference: str
        source_type: str
        uptime: float | None = None
        utilization: float | None = None
        notes: str = ""

    def _ensure_cashflow_evidence_table(c):
        c.execute("""CREATE TABLE IF NOT EXISTS cashflow_evidence (
            id TEXT PRIMARY KEY, farm_id TEXT NOT NULL, decision_id TEXT NOT NULL,
            submitted_at REAL NOT NULL, period_start TEXT NOT NULL, period_end TEXT NOT NULL,
            energy_kwh REAL NOT NULL, energy_cost_total_eur REAL NOT NULL,
            realized_revenue_eur REAL NOT NULL, other_operating_costs_eur REAL NOT NULL,
            realized_net_eur_kwh REAL NOT NULL, energy_meter_reference TEXT NOT NULL,
            revenue_statement_reference TEXT NOT NULL, source_type TEXT NOT NULL,
            uptime REAL, utilization REAL, notes TEXT NOT NULL,
            evidence_status TEXT NOT NULL DEFAULT 'pending_operator_review'
        )""")
        try: c.commit()
        except Exception: pass

    class ScenarioIn(BaseModel):
        energy_kwh: float=100
        energy_cost_eur_kwh: float=0.05
        facility_overhead_kw: float=0.0
        btc_hashprice_usd_ph_day: float=39.64
        eur_usd: float=1.1205
        gpu_hourly_usd: float=1.09
        gpu_power_kw: float=0.35
        gpu_utilization: float=0.70
        gpu_platform_fee: float=0.15
        asic_efficiency_j_th: float=20.0
        btc_device_power_kw: float=3.5
        btc_facility_overhead_kw: float=0.0
        gpu_facility_overhead_kw: float=0.0
        battery_round_trip_efficiency: float=0.90
        battery_degradation_eur_kwh: float=0.015
        grid_export_fee_eur_kwh: float=0.0
        battery_value_eur_kwh: float=0.071
        grid_value_eur_kwh: float=0.055
        gpu_capex_eur: float=0.0
        gpu_lifetime_years: float=5.0
        gpu_maintenance_eur_year: float=0.0
        gpu_uptime: float=0.98
        btc_capex_eur: float=0.0
        btc_lifetime_years: float=4.0
        btc_maintenance_eur_year: float=0.0
        btc_uptime: float=0.98
        pool_fee: float=0.02
        tax_rate: float=0.0

    class RegretAnalysisIn(ScenarioIn):
        samples: int=1000
        seed: int=42

    def _validate_numeric_inputs(x):
        # Reject NaN/Infinity and impossible physical/financial inputs before they
        # can silently become misleading recommendations or non-JSON responses.
        import math
        values=getattr(x,"__dict__",{})
        for key,value in values.items():
            if isinstance(value,(int,float)) and not isinstance(value,bool):
                number=float(value)
                if not math.isfinite(number):
                    raise HTTPException(422, f"{key} must be a finite number")
                # Finite IEEE-754 values can still overflow downstream multiplications.
                # Keep user-controlled magnitudes within a generous, explicit bound.
                if abs(number)>1e12:
                    raise HTTPException(422, f"{key} exceeds the supported numeric range")
        positive=("energy_kwh","eur_usd","gpu_power_kw","asic_efficiency_j_th",
                  "btc_device_power_kw","interval_hours","gpu_lifetime_years","btc_lifetime_years")
        nonnegative=("btc_hashprice_usd_ph_day","gpu_hourly_usd",
                     "facility_overhead_kw","btc_facility_overhead_kw","gpu_facility_overhead_kw",
                     "battery_degradation_eur_kwh","grid_export_fee_eur_kwh","battery_value_eur_kwh",
                     "grid_value_eur_kwh","pv_kwh","battery_capacity_kwh","battery_power_kw",
                     "ai_value_eur_kwh","gpu_capex_eur","btc_capex_eur",
                     "gpu_maintenance_eur_year","btc_maintenance_eur_year")
        unit_interval=("gpu_utilization","gpu_platform_fee","uptime","gpu_uptime","btc_uptime","pool_fee","tax_rate",
                       "battery_charge_efficiency","battery_discharge_efficiency",
                       "battery_round_trip_efficiency")
        for key in positive:
            if key in values and float(values[key]) <= 0:
                raise HTTPException(422, f"{key} must be greater than zero")
        # Bound work factors that control Monte Carlo / simulation cost.
        for key in ("samples","scenarios"):
            if key in values and not 1 <= int(values[key]) <= 10000:
                raise HTTPException(422, f"{key} must be between 1 and 10000")
        if "seed" in values and not -(2**31) <= int(values["seed"]) <= 2**31-1:
            raise HTTPException(422, "seed must fit a signed 32-bit integer")
        for key in nonnegative:
            if key in values and float(values[key]) < 0:
                raise HTTPException(422, f"{key} must be zero or greater")
        if "energy_cost_eur_kwh" in values and not -1.0 <= float(values["energy_cost_eur_kwh"]) <= 10.0:
            raise HTTPException(422, "energy_cost_eur_kwh must be between -1 and 10 EUR/kWh")
        for key in unit_interval:
            if key not in values:
                continue
            lower=0.0 if key in ("gpu_utilization","gpu_platform_fee","uptime","gpu_uptime","btc_uptime","pool_fee","tax_rate") else 0.0000001
            if not lower <= float(values[key]) <= 1:
                raise HTTPException(422, f"{key} must be between zero and one")
        for key in ("battery_soc_pct","battery_reserve_pct"):
            if key in values and not 0 <= float(values[key]) <= 100:
                raise HTTPException(422, f"{key} must be between 0 and 100")
        if "shock_pct" in values and not 0 <= float(values["shock_pct"]) <= 0.80:
            raise HTTPException(422, "shock_pct must be between 0 and 0.8")
        if "risk_aversion" in values and not 0 <= float(values["risk_aversion"]) <= 1:
            raise HTTPException(422, "risk_aversion must be between 0 and 1")
        if "horizon_hours" in values and not 1 <= int(values["horizon_hours"]) <= 72:
            raise HTTPException(422, "horizon_hours must be between 1 and 72")

    def _economics(x):
        _validate_numeric_inputs(x)
        eur_usd=max(float(x.eur_usd),0.01)
        energy_cost=float(x.energy_cost_eur_kwh)
        asic_eff=max(float(x.asic_efficiency_j_th),0.01)
        pool_fee=max(0.0,min(1.0,float(getattr(x,"pool_fee",0.02))))
        tax_rate=max(0.0,min(1.0,float(getattr(x,"tax_rate",0.0))))
        btc_gross=(max(0.0,float(x.btc_hashprice_usd_ph_day))/eur_usd)/(asic_eff*24)*(1-pool_fee)
        btc_overhead=max(0.0,float(getattr(x,"btc_facility_overhead_kw",0.0)))+max(0.0,float(getattr(x,"facility_overhead_kw",0.0)))
        gpu_power=max(float(x.gpu_power_kw),0.01)
        gpu_overhead=max(0.0,float(getattr(x,"gpu_facility_overhead_kw",0.0)))+max(0.0,float(getattr(x,"facility_overhead_kw",0.0)))
        gpu_gross=((max(0.0,float(x.gpu_hourly_usd))/eur_usd)*max(0.0,min(1.0,float(x.gpu_utilization)))*(1-max(0.0,min(0.99,float(x.gpu_platform_fee)))))/gpu_power
        btc_device_power=max(float(getattr(x,"btc_device_power_kw",3.5)),0.01)
        btc_active_value=btc_gross*(btc_device_power/(btc_device_power+btc_overhead)) if btc_overhead else btc_gross
        gpu_active_value=gpu_gross*(gpu_power/(gpu_power+gpu_overhead)) if gpu_overhead else gpu_gross
        btc_uptime=max(0.0,min(1.0,float(getattr(x,"btc_uptime",0.98))))
        gpu_uptime=max(0.0,min(1.0,float(getattr(x,"gpu_uptime",0.98))))
        btc_capex=max(0.0,float(getattr(x,"btc_capex_eur",0.0)))
        gpu_capex=max(0.0,float(getattr(x,"gpu_capex_eur",0.0)))
        btc_life=max(0.01,float(getattr(x,"btc_lifetime_years",4.0)))
        gpu_life=max(0.01,float(getattr(x,"gpu_lifetime_years",5.0)))
        btc_maintenance=max(0.0,float(getattr(x,"btc_maintenance_eur_year",0.0)))
        gpu_maintenance=max(0.0,float(getattr(x,"gpu_maintenance_eur_year",0.0)))
        btc_fixed=(btc_capex/btc_life+btc_maintenance)/((btc_device_power+btc_overhead)*8760)
        gpu_fixed=(gpu_capex/gpu_life+gpu_maintenance)/(gpu_power*8760)
        btc_pre_tax=btc_uptime*(btc_active_value-energy_cost)-btc_fixed
        gpu_pre_tax=gpu_uptime*(gpu_active_value-energy_cost)-gpu_fixed
        btc_value=btc_pre_tax-max(0.0,btc_pre_tax)*tax_rate
        gpu_value=gpu_pre_tax-max(0.0,gpu_pre_tax)*tax_rate
        rte=max(0.01,min(1.0,float(getattr(x,"battery_round_trip_efficiency",0.90))))
        degradation=max(0.0,float(getattr(x,"battery_degradation_eur_kwh",0.015)))
        export_fee=max(0.0,float(getattr(x,"grid_export_fee_eur_kwh",0.0)))
        battery_net=float(x.battery_value_eur_kwh)*rte-degradation
        grid_net=float(x.grid_value_eur_kwh)-export_fee
        # Negative mining/compute margins remain negative; no artificial break-even clamp.
        # Fixed equipment costs are spread over calendar site-energy capacity, while
        # uptime reduces realized revenue and energy consumption. Tax is an operator input.
        battery_net=max(0.0,battery_net)
        grid_net=max(0.0,grid_net)
        return {"AI Compute":gpu_value,"BTC Mining":btc_value,
                "Battery":battery_net-max(0.0,battery_net)*tax_rate,
                "Grid":grid_net-max(0.0,grid_net)*tax_rate}

    def _economic_cost_model(x):
        return {"basis":"EUR per available site kWh; equipment costs amortized over calendar lifetime",
            "gpu":{"capex_eur":float(getattr(x,"gpu_capex_eur",0.0)),
                "lifetime_years":float(getattr(x,"gpu_lifetime_years",5.0)),
                "maintenance_eur_year":float(getattr(x,"gpu_maintenance_eur_year",0.0)),
                "uptime":float(getattr(x,"gpu_uptime",0.98)),
                "depreciation_and_maintenance_eur_kwh":round((float(getattr(x,"gpu_capex_eur",0.0))/float(getattr(x,"gpu_lifetime_years",5.0))+float(getattr(x,"gpu_maintenance_eur_year",0.0)))/(float(getattr(x,"gpu_power_kw",0.35))*8760),6)},
            "btc":{"capex_eur":float(getattr(x,"btc_capex_eur",0.0)),
                "lifetime_years":float(getattr(x,"btc_lifetime_years",4.0)),
                "maintenance_eur_year":float(getattr(x,"btc_maintenance_eur_year",0.0)),
                "uptime":float(getattr(x,"btc_uptime",0.98)),
                "pool_fee":float(getattr(x,"pool_fee",0.02)),
                "depreciation_and_maintenance_eur_kwh":round((float(getattr(x,"btc_capex_eur",0.0))/float(getattr(x,"btc_lifetime_years",4.0))+float(getattr(x,"btc_maintenance_eur_year",0.0)))/((float(getattr(x,"btc_device_power_kw",3.5))+max(0.0,float(getattr(x,"btc_facility_overhead_kw",0.0)))+max(0.0,float(getattr(x,"facility_overhead_kw",0.0))))*8760),6)},
            "tax_rate":float(getattr(x,"tax_rate",0.0)),
            "warning":"Tax rate and cost assumptions are user supplied; not tax advice. Site/network limits and one-off installation costs are not modeled."}

    def _btc_mining_metrics(x):
        """Expose BTC miner economics on a consistent site-kWh and daily basis."""
        import math
        _validate_numeric_inputs(x)
        device_power=max(0.01,float(getattr(x,"btc_device_power_kw",3.5)))
        overhead=max(0.0,float(getattr(x,"btc_facility_overhead_kw",0.0)))+max(0.0,float(getattr(x,"facility_overhead_kw",0.0)))
        site_power=device_power+overhead
        efficiency=max(0.01,float(getattr(x,"asic_efficiency_j_th",20.0)))
        pool_fee=max(0.0,min(0.99,float(getattr(x,"pool_fee",0.02))))
        uptime=max(0.0,min(1.0,float(getattr(x,"btc_uptime",0.98))))
        eur_usd=max(0.01,float(x.eur_usd))
        hashprice=max(0.0,float(x.btc_hashprice_usd_ph_day))
        hashrate_th_s=device_power*1000.0/efficiency
        hashrate_ph_s=hashrate_th_s/1000.0
        gross_daily_eur=hashprice*hashrate_ph_s/eur_usd
        gross_site_kwh=(hashprice/eur_usd)/(efficiency*24.0)*(device_power/site_power)
        net_revenue_site_kwh=gross_site_kwh*(1.0-pool_fee)
        capex=max(0.0,float(getattr(x,"btc_capex_eur",0.0)))
        life=max(0.01,float(getattr(x,"btc_lifetime_years",4.0)))
        maintenance=max(0.0,float(getattr(x,"btc_maintenance_eur_year",0.0)))
        annual_fixed=capex/life+maintenance
        fixed_per_available_kwh=annual_fixed/(site_power*8760.0)
        energy_cost=float(x.energy_cost_eur_kwh)
        break_even_energy=(net_revenue_site_kwh-fixed_per_available_kwh/uptime
                           if uptime>0 else None)
        break_even_hashprice=((energy_cost+fixed_per_available_kwh/max(uptime,1e-12))
            *eur_usd*efficiency*24.0*(site_power/device_power)/(1.0-pool_fee))
        economics=_economics(x)
        net_per_available_kwh=float(economics["BTC Mining"])
        return {
            "status":"modeled_not_settled",
            "effective_hashrate_th_s":round(hashrate_th_s,3),
            "asic_efficiency_j_th":round(efficiency,3),
            "device_power_kw":round(device_power,4),
            "facility_overhead_kw":round(overhead,4),
            "total_site_power_kw":round(site_power,4),
            "pool_fee":round(pool_fee,4),
            "uptime":round(uptime,4),
            "gross_revenue_eur_day_before_pool_fee":round(gross_daily_eur,4),
            "net_revenue_eur_per_available_site_kwh_before_energy_and_fixed_costs":round(net_revenue_site_kwh,6),
            "annualized_capex_and_maintenance_eur":round(annual_fixed,2),
            "fixed_cost_eur_per_available_site_kwh":round(fixed_per_available_kwh,6),
            "break_even_energy_cost_eur_kwh":round(break_even_energy,6) if break_even_energy is not None else None,
            "break_even_hashprice_usd_ph_day":round(break_even_hashprice,4),
            "modeled_net_eur_per_available_site_kwh":round(net_per_available_kwh,6),
            "modeled_net_eur_day_at_full_site_capacity":round(net_per_available_kwh*site_power*24.0,4),
            "realized_pool_payout_verified":False,
        }

    def _market_feed_host_allowed(feed_url):
        # Require an exact operator-supplied hostname allowlist; HTTPS alone is not enough.
        try:
            parsed=urlparse(feed_url)
            if parsed.scheme!="https" or not parsed.hostname or parsed.username or parsed.password:
                return False
            if parsed.port not in (None,443):
                return False
            host=parsed.hostname.rstrip(".").lower()
            allowed={h.strip().rstrip(".").lower() for h in os.getenv("SYNPORA_MARKET_DATA_ALLOWED_HOSTS","").split(",") if h.strip()}
            if not allowed or host not in allowed:
                return False
            import ipaddress
            try:
                return ipaddress.ip_address(host).is_global
            except ValueError:
                return not (host=="localhost" or host.endswith(".localhost") or host.endswith(".local") or host.endswith(".internal"))
        except Exception:
            return False

    def _open_market_feed(feed_url, timeout=5, headers=None):
        # Reject private DNS targets and redirects to prevent internal-service SSRF.
        import socket, ipaddress, urllib.request
        host=urlparse(feed_url).hostname
        if not host:
            raise ValueError("Market feed host is missing")
        addresses=socket.getaddrinfo(host,443,type=socket.SOCK_STREAM)
        if not addresses or any(not ipaddress.ip_address(item[4][0]).is_global for item in addresses):
            raise ValueError("Market feed host resolves to a non-public address")
        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, req, fp, code, msg, headers, newurl):
                return None
        opener=urllib.request.build_opener(NoRedirect)
        request=urllib.request.Request(feed_url,headers=headers or {"Accept":"application/json"})
        return opener.open(request,timeout=timeout)

    _provider_json_cache={}
    _provider_json_cache_at={}

    def _provider_json(url, headers=None, ttl_seconds=300, timeout=5, attempts=3):
        now=time.time()
        if url in _provider_json_cache and now-_provider_json_cache_at.get(url,0)<ttl_seconds:
            return _provider_json_cache[url]
        raw=_provider_request_json(url,headers=headers,timeout=timeout,attempts=attempts)
        _provider_json_cache[url]=raw
        _provider_json_cache_at[url]=time.time()
        return raw

    def _provider_json_post(url, payload, headers=None, ttl_seconds=300):
        body=json.dumps(payload,separators=(",",":")).encode("utf-8")
        cache_key=url+"|POST|"+body.decode("utf-8")
        if cache_key in _provider_json_cache and time.time()-_provider_json_cache_at.get(cache_key,0)<ttl_seconds:
            return _provider_json_cache[cache_key]
        request_headers=dict(headers or {"User-Agent":"SYNPORA/1.3.0","Accept":"application/json"})
        request_headers["Content-Type"]="application/json"
        raw=_provider_request_json(url,headers=request_headers,timeout=5,attempts=3,data=body,method="POST")
        _provider_json_cache[cache_key]=raw
        _provider_json_cache_at[cache_key]=time.time()
        return raw

    def _parse_provider_timestamp(value):
        from datetime import datetime, timezone
        if isinstance(value,(int,float)):
            number=float(value)
            return number/1000.0 if number>1e11 else number
        if isinstance(value,str):
            parsed=datetime.fromisoformat(value.replace("Z","+00:00"))
            if parsed.tzinfo is None:
                parsed=parsed.replace(tzinfo=timezone.utc)
            return parsed.timestamp()
        raise ValueError("Unsupported provider timestamp")

    def _mempool_network_observation(raw, now):
        """Validate Mempool's live network hashrate/difficulty response."""
        import math
        if not isinstance(raw, dict):
            return {}
        result = {}
        try:
            hashrate_hs = float(raw.get("currentHashrate"))
            hashrate_eh = hashrate_hs / 1e18
            if math.isfinite(hashrate_hs) and hashrate_hs > 0 and math.isfinite(hashrate_eh) and hashrate_eh > 0:
                result["networkHashrate"] = {
                    "value": hashrate_eh, "observed_at": float(now),
                    "provider": "Mempool.space live network hashrate API",
                }
        except (TypeError, ValueError, OverflowError):
            pass
        try:
            difficulty = float(raw.get("currentDifficulty"))
            if math.isfinite(difficulty) and difficulty > 0:
                result["difficulty"] = {
                    "value": difficulty, "observed_at": float(now),
                    "provider": "Mempool.space live network hashrate API",
                }
        except (TypeError, ValueError, OverflowError):
            pass
        history=[]
        raw_history=raw.get("hashrates",[])
        if isinstance(raw_history,list):
            for point in raw_history:
                if not isinstance(point,dict):
                    continue
                try:
                    stamp=float(point.get("timestamp"))
                    value=float(point.get("avgHashrate"))/1e18
                    if math.isfinite(stamp) and stamp>0 and math.isfinite(value) and value>0:
                        history.append({"timestamp":stamp,"hashrate_eh":value,
                                        "provider":"Mempool.space live network hashrate API"})
                except (TypeError,ValueError,OverflowError):
                    continue
        if history:
            result["networkHashrateHistory"]=sorted(
                {item["timestamp"]:item for item in history}.values(),
                key=lambda item:item["timestamp"])[-62:]
        return result

    def _fetch_builtin_market_sources(out):
        # Source adapters use public APIs with bounded caching and explicit provenance.
        import math, urllib.parse, urllib.error, logging
        logger=logging.getLogger("synpora.market_provider")
        logger.setLevel(logging.INFO)
        now=time.time()
        meta=out.setdefault("_fieldMeta",{})
        if os.getenv("SYNPORA_DISABLE_BUILTIN_MARKET_SOURCES","").strip().lower() in ("1","true","yes"):
            return out
        # Mempool.space publishes a live network hashrate estimate and current
        # difficulty. The response schema and units are validated before use;
        # networkHashrate is stored in EH/s, matching SYNPORA's history schema.
        try:
            mempool_url="https://mempool.space/api/v1/mining/hashrate/1m"
            mempool_raw=_provider_json(
                mempool_url, headers={"User-Agent":"SYNPORA/1.3.0","Accept":"application/json"},
                ttl_seconds=300, timeout=3, attempts=1)
            mempool_observed_at=_provider_json_cache_at.get(mempool_url, now)
            mempool_observation=_mempool_network_observation(mempool_raw, mempool_observed_at)
            history=mempool_observation.get("networkHashrateHistory")
            if history:
                out["networkHashrateHistory"]=history
            for key, source_key in (("networkHashrate","networkHashrate"),("difficulty","difficulty")):
                observation=mempool_observation.get(source_key)
                if not observation:
                    continue
                existing=meta.get(key,{})
                try:
                    existing_age=now-float(existing.get("observed_at"))
                    existing_fresh=(existing.get("source")=="external" and existing.get("valid",False)
                                    and -60<=existing_age<=900)
                except (TypeError,ValueError):
                    existing_fresh=False
                if not existing_fresh:
                    out[key]=observation["value"]
                    meta[key]={"source":"external","provider":observation["provider"],
                        "source_url":mempool_url,"observed_at":observation["observed_at"],
                        "age_seconds":0.0,"valid":True}
        except Exception as exc:
            logger.warning("Market provider %s failed (%s).", "mempool_network_hashrate", _provider_error_label(exc))
        # Timestamped public fallback for BTC hashprice if Startmining is unavailable or stale.
        try:
            hp_meta=meta.get("hashpriceUsd",{})
            hp_stamp=hp_meta.get("observed_at")
            hp_age=now-float(hp_stamp) if hp_stamp is not None else float("inf")
            hp_value=float(out.get("hashpriceUsd"))
            hp_fresh=hp_meta.get("source")=="external" and hp_meta.get("valid",False) and math.isfinite(hp_value) and hp_value>0 and -60<=hp_age<=900
        except (TypeError,ValueError):
            hp_fresh=False
        stratum_ok=hp_fresh
        if not hp_fresh:
            try:
                raw=_provider_json("https://stratumv2.com/api/hashprice",headers={"User-Agent":"SYNPORA/1.3.0","Accept":"application/json"},ttl_seconds=60)
                observed_at=_parse_provider_timestamp(raw.get("timestamp"))
                age=now-observed_at
                hashprice=float(raw.get("pricePerPH"))
                btc_price=float(raw.get("btcPrice"))
                if -60<=age<=300 and math.isfinite(hashprice) and hashprice>0 and math.isfinite(btc_price) and btc_price>0:
                    out["hashpriceUsd"]=hashprice
                    out["btcPrice"]=btc_price
                    stratum_ok=True
                    meta["hashpriceUsd"]={"source":"external","provider":"Stratum V2 hashprice API",
                        "source_url":"https://stratumv2.com/api/hashprice","observed_at":observed_at,
                        "age_seconds":round(age,1),"valid":True}
                    meta["btcPrice"]={"source":"external","provider":"Stratum V2 hashprice API",
                        "source_url":"https://stratumv2.com/api/hashprice","observed_at":observed_at,
                        "age_seconds":round(age,1),"valid":True}
                    try:
                        difficulty=float(raw.get("difficulty"))
                        if math.isfinite(difficulty) and difficulty>0:
                            out["difficulty"]=difficulty
                            meta["difficulty"]={"source":"external","provider":"Stratum V2 hashprice API",
                                "source_url":"https://stratumv2.com/api/hashprice","observed_at":observed_at,
                                "age_seconds":round(age,1),"valid":True}
                    except (TypeError,ValueError):
                        pass
            except Exception as exc:
                logger.warning("Market provider %s failed (%s).", "stratumv2_hashprice", _provider_error_label(exc))
            if not stratum_ok:
                logger.warning("Market provider %s returned no fresh usable observation.", "stratumv2_hashprice")
        # Frankfurter's daily EUR/USD rate; the rate's own date, not fetch time, controls freshness.
        frankfurter_ok=False
        try:
            raw=_provider_json("https://api.frankfurter.dev/v2/providers/ecb/rate/eur/usd",ttl_seconds=3600)
            rate=float(raw.get("rate"))
            rate_ts=_parse_provider_timestamp(raw.get("date"))
            age=now-rate_ts
            if math.isfinite(rate) and rate>0 and -86400<=age<=96*3600:
                out["eurUsd"]=rate
                frankfurter_ok=True
                meta["eurUsd"]={"source":"external","provider":"Frankfurter ECB daily EUR/USD",
                    "source_url":"https://api.frankfurter.dev/v2/providers/ecb/rate/eur/usd",
                    "observed_at":rate_ts,"age_seconds":round(age,1),"valid":True}
        except Exception as exc:
            logger.warning("Market provider %s failed (%s).", "frankfurter_eur_usd", _provider_error_label(exc))
        if not frankfurter_ok:
            logger.warning("Market provider %s returned no fresh usable observation.", "frankfurter_eur_usd")
        # Regional electricity prices are deliberately not fetched as global market data.
        # The legacy Austria field remains a reference-only compatibility field; it is never
        # treated as a site tariff or used to qualify international market snapshots.
        # Zarobit publishes an anonymous, provenance-tagged GPU rental listing API.
        # Poll at most every 15 minutes to stay within its documented anonymous daily quota.
        zarobit_ok=False
        try:
            zarobit_url="https://api.zarobit.com/api/v1/prices/current?gpu_model=L40S&price_type=on_demand&limit=100"
            raw=_provider_json(zarobit_url,headers={"User-Agent":"SYNPORA/1.3.0","Accept":"application/json"},ttl_seconds=900)
            offers=(raw if isinstance(raw,list) else
                raw.get("data",raw.get("offers",raw.get("results",[]))) if isinstance(raw,dict) else [])
            prices=[]; observed=[]
            counts={"offers":len(offers) if isinstance(offers,list) else 0,
                "l40s":0,"on_demand":0,"priced":0,"timestamped":0,"fresh":0}
            for offer in offers if isinstance(offers,list) else []:
                if not isinstance(offer,dict):
                    continue
                model=str(offer.get("gpu_model",offer.get("gpu_name",offer.get("model","")))).upper()
                if "L40S" not in model:
                    continue
                counts["l40s"]+=1
                price_type=str(offer.get("price_type",offer.get("pricing_type","on_demand"))).lower()
                if price_type not in ("on_demand","ondemand","hourly"):
                    continue
                counts["on_demand"]+=1
                try:
                    raw_hourly=offer.get("price_usd_per_gpu_hour",offer.get("hourly_price_usd",offer.get("price_per_hour_usd")))
                    hourly=float(raw_hourly)
                    if not math.isfinite(hourly) or hourly<=0:
                        continue
                    counts["priced"]+=1
                    raw_stamp=offer.get("collected_at",offer.get("updated_at",offer.get("observed_at",offer.get("timestamp"))))
                    stamp=_parse_provider_timestamp(raw_stamp)
                    counts["timestamped"]+=1
                    age=now-stamp
                    if -60<=age<=900:
                        prices.append(hourly); observed.append(stamp); counts["fresh"]+=1
                except (TypeError,ValueError):
                    continue
            if prices:
                prices.sort()
                median=prices[len(prices)//2] if len(prices)%2 else (prices[len(prices)//2-1]+prices[len(prices)//2])/2
                observed_at=max(observed)
                out["gpuHourlyUsd"]=median
                zarobit_ok=True
                meta["gpuHourlyUsd"]={"source":"external","provider":"Zarobit L40S on-demand listing median",
                    "source_url":zarobit_url,"license":"CC BY 4.0; attribute Zarobit",
                    "observed_at":observed_at,"age_seconds":round(now-observed_at,1),
                    "offer_count":len(prices),"valid":True}
        except Exception as exc:
            logger.warning("Market provider %s failed (%s).", "zarobit_l40s", _provider_error_label(exc))
        lium_ok=False
        # Zarobit's current-listing timestamps can lag even while its API returns HTTP 200.
        # Use Lium's public, timestamped rentable-node feed as a no-key live fallback.
        lium_fallback_enabled=os.getenv("SYNPORA_ENABLE_LIUM_FALLBACK","true").strip().lower() in ("1","true","yes")
        if not zarobit_ok and lium_fallback_enabled:
            try:
                lium_url="https://lium.io/api/public/v1/nodes"
                # Lium is a best-effort public fallback. Fail fast so an unresponsive
                # endpoint does not hold up the collector; Zarobit was already checked
                # and the configured Vast.ai provider is attempted immediately afterward.
                lium_raw=_provider_json(lium_url,
                    headers={"User-Agent":"SYNPORA/1.3.0","Accept":"application/json"},
                    ttl_seconds=60, timeout=2, attempts=1)
                lium_observation=_lium_l40s_price_observation(lium_raw,time.time())
                if lium_observation:
                    out["gpuHourlyUsd"]=lium_observation["price_usd_per_gpu_hour"]
                    meta["gpuHourlyUsd"]={"source":"external","provider":"Lium public L40S rentable-node median",
                        "source_url":lium_url,
                        "observed_at":lium_observation["observed_at"],
                        "age_seconds":lium_observation["age_seconds"],
                        "offer_count":lium_observation["offer_count"],"valid":True}
                    lium_ok=True
                    logger.info("Market provider %s supplied %s fresh rentable L40S offers (age=%ss).",
                        "lium_l40s",lium_observation["offer_count"],lium_observation["age_seconds"])
            except Exception as exc:
                logger.warning("Market provider %s failed (%s).","lium_l40s",_provider_error_label(exc))
        if not zarobit_ok and not lium_ok:
            # Public-feed staleness is an expected fallback condition, not by itself a
            # collector failure. Log it at INFO; the keyed fallback below records its own
            # explicit warning if it cannot supply a valid current price.
            logger.info("No fresh usable L40S offers from public feeds; attempting Vast.ai fallback if configured. Zarobit counts=%s.",
                counts if "counts" in locals() else {"response":"unavailable"})
        # Vast.ai offer sampling is optional and requires the operator's own API key.
        vast_key=os.getenv("SYNPORA_VAST_API_KEY","").strip()
        # Prefer the fresh, timestamped public market median. Vast.ai is an operator-key
        # fallback only when the public source did not yield a valid fresh observation.
        public_gpu_meta=meta.get("gpuHourlyUsd",{})
        public_gpu_available=_is_fresh_public_gpu_observation(public_gpu_meta)
        if not public_gpu_available and not vast_key:
            logger.warning("No fresh public L40S quote and Vast.ai fallback is disabled because SYNPORA_VAST_API_KEY is missing; GPU pricing will remain reference-only.")
        if vast_key and not public_gpu_available:
            try:
                offers=_vastai_l40s_offers(vast_key,_provider_json,_provider_json_post)
                prices=[]
                for offer in offers if isinstance(offers,list) else []:
                    if not isinstance(offer,dict):
                        continue
                    gpu_name=str(offer.get("gpu_name",offer.get("gpu_name_display",""))).upper()
                    if "L40S" not in gpu_name:
                        continue
                    try:
                        hourly=float(offer.get("dph_total",offer.get("dph")))
                        count=max(1,int(offer.get("num_gpus",offer.get("gpu_count",1)) or 1))
                        if math.isfinite(hourly) and hourly>0:
                            prices.append(hourly/count)
                    except (TypeError,ValueError):
                        continue
                if prices:
                    prices.sort()
                    median=prices[len(prices)//2] if len(prices)%2 else (prices[len(prices)//2-1]+prices[len(prices)//2])/2
                    out["gpuHourlyUsd"]=median
                    meta["gpuHourlyUsd"]={"source":"external","provider":"Vast.ai L40S marketplace median",
                        "source_url":"https://vast.ai/developers/api",
                        "observed_at":now,"age_seconds":0.0,"offer_count":len(prices),"valid":True}
                    logger.info("Market provider %s supplied %s current rentable L40S offers.",
                        "vastai_l40s",len(prices))
                else:
                    logger.warning("Market provider %s returned no usable L40S prices; response_offers=%s.",
                        "vastai_l40s", len(offers) if isinstance(offers,list) else 0)
            except urllib.error.HTTPError as exc:
                # Never log headers, URLs with credentials, or the API key. For a 400,
                # retain only a short, sanitized JSON error message to diagnose query schema.
                detail=""
                if exc.code == 400:
                    try:
                        error_payload=json.loads(exc.read(4096).decode("utf-8","replace"))
                        if isinstance(error_payload,dict):
                            candidate=error_payload.get("detail",error_payload.get("message",error_payload.get("error","")))
                            if isinstance(candidate,str):
                                detail=" ".join(ch for ch in candidate if ch.isprintable()).replace(vast_key,"[redacted]")[:160]
                    except Exception:
                        detail=""
                if exc.code in (401, 403):
                    logger.warning("Market provider %s rejected the request (HTTP %s); verify the API key and read permissions.", "vastai_l40s", exc.code)
                elif exc.code == 400 and detail:
                    logger.warning("Market provider %s rejected the query (HTTP 400): %s", "vastai_l40s", detail)
                else:
                    logger.warning("Market provider %s failed (HTTP %s).", "vastai_l40s", exc.code)
            except Exception as exc:
                logger.warning("Market provider %s failed (%s).", "vastai_l40s", _provider_error_label(exc))
        return out

    def _external_market():
        import urllib.request
        out={}
        try:
            raw=_provider_json("https://pro.startmining.io/api/market-summary",headers={"User-Agent":"SYNPORA/1.3.0","Accept":"application/json"},ttl_seconds=60)
            if isinstance(raw,dict):
                out.update(raw)
                # The public endpoint is cached for 1–5 minutes. Use a provider timestamp
                # when supplied; otherwise record the successful fetch time and its bounded cache TTL.
                stamp_value=raw.get("timestamp",raw.get("updatedAt",raw.get("updated_at")))
                try: observed_at=_parse_provider_timestamp(stamp_value) if stamp_value is not None else time.time()
                except Exception: observed_at=time.time()
                age=time.time()-observed_at
                if -60<=age<=900:
                    field_meta=out.setdefault("_fieldMeta",{})
                    for key in ("btcPrice","hashpriceUsd","difficulty","networkHashrate"):
                        value=raw.get(key)
                        try: valid_value=value is not None and __import__("math").isfinite(float(value)) and float(value)>0
                        except (TypeError,ValueError): valid_value=False
                        if valid_value:
                            field_meta[key]={"source":"external","provider":"Startmining API",
                                "source_url":"https://pro.startmining.io/api/market-summary",
                                "observed_at":observed_at,"age_seconds":round(age,1),"valid":True}
        except Exception as exc:
            logger=logging.getLogger("synpora.market_provider")
            logger.warning("Market provider %s failed (%s).", "startmining_market_summary", _provider_error_label(exc))
        out=_fetch_builtin_market_sources(out)
        # Optional operator-configured provider for the four fields needed by learning.
        # It must be HTTPS and include a recent Unix timestamp (seconds or milliseconds).
        feed_url=os.getenv("SYNPORA_MARKET_DATA_URL","").strip()
        if feed_url:
            out["_configuredFeedConfigured"]=True
            parsed=urlparse(feed_url)
            if _market_feed_host_allowed(feed_url):
                try:
                    headers={"User-Agent":"SYNPORA/1.0","Accept":"application/json"}
                    api_key=os.getenv("SYNPORA_MARKET_DATA_API_KEY","").strip()
                    if api_key:
                        headers["Authorization"]="Bearer "+api_key
                    req=urllib.request.Request(feed_url,headers=headers)
                    with _open_market_feed(feed_url,timeout=5,headers=headers) as r:
                        feed=json.loads(r.read(262145).decode())
                    if len(json.dumps(feed))>262144:
                        raise ValueError("Market feed response is too large")
                    if isinstance(feed,dict):
                        observed=feed.get("timestamp",feed.get("observed_at"))
                        observed=float(observed)
                        if observed>1e11: observed/=1000.0
                        age=time.time()-observed
                        if -60<=age<=900:
                            mapping={
                                "btc_hashprice_usd_ph_day":("hashpriceUsd",("btc_hashprice_usd_ph_day","hashprice_usd_ph_day")),
                                "gpu_l40s_usd_hour":("gpuHourlyUsd",("gpu_l40s_usd_hour","gpu_hourly_usd","gpuHourlyUsd")),
                                "eur_usd":("eurUsd",("eur_usd","eurUsd")),
                                "austria_spot_eur_kwh":("austriaSpotEurKwh",("austria_spot_eur_kwh","austriaSpotEurKwh")),
                                "site_energy_cost_eur_kwh":("siteEnergyCostEurKwh",("site_energy_cost_eur_kwh","site_energy_price_eur_kwh")),
                                "gpu_l40s_power_kw":("gpuPowerKw",("gpu_l40s_power_kw","gpuPowerKw")),
                                "gpu_utilization":("gpuUtilization",("gpu_utilization","gpuUtilization")),
                                "gpu_platform_fee":("gpuPlatformFee",("gpu_platform_fee","gpuPlatformFee")),
                            }
                            accepted=0
                            feed_meta=out.setdefault("_fieldMeta",{})
                            feed_source=str(feed.get("source","configured_external_feed"))[:80]
                            for _field,(target,aliases) in mapping.items():
                                value=next((feed[k] for k in aliases if k in feed),None)
                                try:
                                    number=float(value)
                                    if not __import__("math").isfinite(number): continue
                                    if _field in ("gpu_utilization","gpu_platform_fee"):
                                        if not 0<=number<=1: continue
                                    elif _field in ("austria_spot_eur_kwh","site_energy_cost_eur_kwh"):
                                        if not -1.0<=number<=10.0: continue
                                    elif number<=0: continue
                                    out[target]=number
                                    feed_meta[target]={"source":"external","provider":feed_source,
                                        "observed_at":observed,"age_seconds":round(age,1),"valid":True}
                                    accepted+=1
                                except (TypeError,ValueError):
                                    continue
                            if accepted:
                                out["_configuredFeedAccepted"]=True
                                out["_configuredFeedObservedAt"]=observed
                                out["_configuredFeedSource"]=feed_source
                except Exception:
                    # Fail closed: unavailable, malformed, oversized, unsafe or stale provider data is ignored.
                    pass
            else:
                out["_configuredFeedRejected"]=True
        return out

    def _market_quality(ext, now=None):
        # A field is external only when a validated provider returned a finite value.
        import math
        now=time.time() if now is None else float(now)
        observed={}
        field_meta=ext.get("_fieldMeta",{}) if isinstance(ext.get("_fieldMeta",{}),dict) else {}
        for name,key in (("btc_price_usd","btcPrice"),("btc_hashprice_usd_ph_day","hashpriceUsd"),
                         ("btc_difficulty","difficulty"),("network_hashrate_eh","networkHashrate")):
            value=ext.get(key); meta=field_meta.get(key,{})
            try:
                number=float(value)
                age=now-float(meta.get("observed_at")) if meta.get("observed_at") is not None else None
                provider=str(meta.get("provider","unknown"))
                max_age=300 if provider.startswith("Stratum V2") else 900
                ok=(math.isfinite(number) and number>0 and meta.get("source")=="external" and meta.get("valid",False)
                    and age is not None and -60<=age<=max_age)
            except (TypeError,ValueError):
                ok=False; number=None; age=None; provider="unknown"; meta={}
            field={"available":bool(ok),"source":"external" if ok else "missing","value":number if ok else None}
            if ok:
                field.update({"provider":provider,"age_seconds":round(max(0.0,age),1),
                    "observed_at":float(meta.get("observed_at")),"source_url":meta.get("source_url")})
            observed[name]=field
        configured=bool(ext.get("_configuredFeedConfigured") or ext.get("_configuredFeedAccepted"))
        accepted=bool(ext.get("_configuredFeedAccepted"))
        feed_age=(now-float(ext.get("_configuredFeedObservedAt",0))) if accepted else None
        feed_fresh=accepted and feed_age is not None and -60<=feed_age<=900
        refs={
            "eur_usd":("eurUsd",1.1205,lambda v:float(v)>0),
            "austria_spot_eur_kwh":("austriaSpotEurKwh",0.2055,lambda v:-1.0<=float(v)<=10.0),
            # Site electricity is optional and only accepted from an operator-supplied timestamped feed.
            "site_energy_cost_eur_kwh":("siteEnergyCostEurKwh",None,lambda v:v is not None and -1.0<=float(v)<=10.0),
            "gpu_l40s_usd_hour":("gpuHourlyUsd",1.09,lambda v:float(v)>0),
        }
        for name,(key,fallback,valid) in refs.items():
            value=ext.get(key)
            meta=field_meta.get(key,{})
            try:
                age=now-float(meta.get("observed_at")) if meta.get("observed_at") is not None else None
                provider=str(meta.get("provider","unknown"))
                max_age=(96*3600 if key=="eurUsd" and provider.startswith("Frankfurter") else
                         7200 if key=="austriaSpotEurKwh" and "Energy-Charts" in provider else 900)
                fresh=(meta.get("source")=="external" and meta.get("valid",False) and age is not None
                       and -60<=age<=max_age and valid(value))
                if key=="austriaSpotEurKwh" and meta.get("valid_until") is not None:
                    fresh=fresh and float(meta["valid_until"])>now
                if ext.get("_configuredFeedAccepted") and provider==str(ext.get("_configuredFeedSource","")):
                    fresh=fresh and feed_fresh
            except (TypeError,ValueError):
                fresh=False
                age=None
                provider="unknown"
            if fresh:
                observed[name]={"available":True,"source":"external","value":float(value),
                    "provider":provider,"age_seconds":round(max(0.0,age),1) if age is not None else None,
                    "observed_at":float(meta.get("observed_at"))}
                if meta.get("source_url"):
                    observed[name]["source_url"]=meta["source_url"]
                if meta.get("license"):
                    observed[name]["license"]=meta["license"]
                if meta.get("offer_count") is not None:
                    observed[name]["offer_count"]=meta["offer_count"]
                if meta.get("valid_until") is not None:
                    observed[name]["valid_until"]=meta.get("valid_until")
            else:
                if fallback is None:
                    observed[name]={"available":False,"source":"missing","value":None}
                else:
                    observed[name]={"available":True,"source":"reference","value":fallback}
        live=sum(1 for v in observed.values() if v["source"]=="external")
        reference=sum(1 for v in observed.values() if v["source"]=="reference")
        # A missing site tariff is an optional limitation for global market readiness,
        # not a missing global market feed.
        missing=sum(1 for name,v in observed.items() if v["source"]=="missing" and name!="site_energy_cost_eur_kwh")
        # Global market readiness is independent of any one country's electricity market.
        # Energy prices remain optional, regional/site-specific inputs, never a universal live-data gate.
        critical=("btc_hashprice_usd_ph_day","gpu_l40s_usd_hour","eur_usd")
        all_critical_external=all(observed[k]["source"]=="external" for k in critical)
        warnings=[]
        if missing: warnings.append("External Bitcoin market feed is incomplete; missing values are not represented as live.")
        if reference: warnings.append("Some EUR/USD, regional energy or GPU pricing fields contain reference values, not verified live quotes.")
        if observed["site_energy_cost_eur_kwh"]["source"]!="external":
            warnings.append("No verified site-specific tariff series is available for historical model fitting or snapshot-priced benchmarks; walk-forward backtests can instead accept an explicit constant site tariff, and online learning can use each decision's captured tariff.")
        if observed["gpu_l40s_usd_hour"]["source"]!="external" and not os.getenv("SYNPORA_VAST_API_KEY","").strip():
            warnings.append("Set SYNPORA_VAST_API_KEY to sample live L40S rental offers from Vast.ai; otherwise GPU pricing remains a reference value unless supplied by the configured feed.")
        if configured and not feed_fresh:
            warnings.append("Configured market feed is stale, invalid, or not HTTPS/allowlisted; its values were not accepted.")
        if ext.get("_configuredFeedRejected"):
            warnings.append("Configured market feed host is not in SYNPORA_MARKET_DATA_ALLOWED_HOSTS or its URL is unsafe.")
        return {"fields":observed,"external_fields":live,"reference_fields":reference,"missing_fields":missing,
                "site_energy_tariff_available":observed["site_energy_cost_eur_kwh"]["source"]=="external",
                "status":"live" if all_critical_external else ("partial" if live else "fallback"),
                "generated_at":now,"configured_feed_accepted":bool(feed_fresh),
                "configured_feed_source":ext.get("_configuredFeedSource") if feed_fresh else None,
                "configured_feed_age_seconds":round(feed_age,1) if feed_fresh else None,
                "warnings":warnings}

    def _market_snapshot_freshness(c, now=None):
        # Reference snapshots must not be mistaken for live observations.
        now=time.time() if now is None else float(now)
        try:
            row=c.execute("SELECT ts,payload FROM market_snapshots ORDER BY ts DESC LIMIT 1").fetchone()
        except Exception:
            row=None
        if not row:
            return {"available":False,"age_seconds":None,"status":"missing","source":None,
                    "warnings":["No stored market snapshot is available."]}
        try:
            ts=float(row[0])
            payload=json.loads(row[1] or "{}")
            age=max(0.0,now-ts)
        except Exception:
            return {"available":False,"age_seconds":None,"status":"invalid","source":None,
                    "warnings":["Latest market snapshot timestamp or payload is invalid."]}
        source=payload.get("source","unknown") if isinstance(payload,dict) else "unknown"
        quality=payload.get("data_quality",{}) if isinstance(payload,dict) else {}
        overall=quality.get("status") if isinstance(quality,dict) else None
        stale=age>900
        warnings=[]
        if stale:
            warnings.append("Latest stored market snapshot is older than 15 minutes.")
        if source in ("manual_reference_snapshot","startmining_external_plus_reference_prices") or overall in ("reference","fallback","partial"):
            warnings.append("Stored snapshot includes reference values or incomplete external market data.")
        return {"available":True,"timestamp":ts,"age_seconds":round(age,1),
                "status":"stale" if stale else ("reference_or_partial" if warnings else "fresh"),
                "source":source,"source_quality":overall,"warnings":warnings}

    def _forecast_quality(rows, models, confidence, hours):
        import math
        market_values=[float(row[k]) for row in rows for k in ("btc_hashprice_usd_ph_day","gpu_hourly_usd")]
        energy_values=[float(row["forecast_energy_cost_eur_kwh"]) for row in rows]
        finite=all(math.isfinite(v) for v in market_values+energy_values)
        market_nonnegative=all(v>=0 for v in market_values)
        # Site tariffs are signed: negative prices are valid credits, but keep the
        # same physical input bounds as ScenarioIn to reject corrupt forecasts.
        energy_in_range=all(-1.0<=v<=10.0 for v in energy_values)
        valid=finite and market_nonnegative and energy_in_range
        readiness={k:bool(v.get("ready")) for k,v in models.items()}
        readiness_by_horizon={k:v.get("ready_by_horizon",{}) for k,v in models.items()
                              if isinstance(v,dict) and v.get("ready_by_horizon")}
        ready_count=sum(readiness.values())
        warnings=[]
        if not finite: warnings.append("Forecast contains non-finite values.")
        if not market_nonnegative: warnings.append("Forecast contains negative market revenue values.")
        if not energy_in_range: warnings.append("Forecast energy tariff is outside the supported range [-1, 10] EUR/kWh.")
        if ready_count<3: warnings.append("Insufficient separated horizon-specific training origins; persistence or unverified fallback is used.")
        if any(float(v)<0.60 for v in confidence.values()): warnings.append("At least one forecast series has low confidence.")
        return {"valid":valid,"historical_models_ready":ready_count,"model_readiness":readiness,
                "model_readiness_by_horizon":readiness_by_horizon,
                "confidence_by_series":confidence,"horizon_hours":hours,
                "status":"data_ready_unvalidated" if valid and ready_count==3 else ("degraded" if valid else "invalid"),
                "warnings":warnings+["Data freshness and sample readiness do not establish empirical forecast skill; independent 1h/6h/24h/72h out-of-sample release validation is required."]}

    def _ensure_market_table(c):
        if c.is_postgres:
            statements=["""CREATE TABLE IF NOT EXISTS market_snapshots(
                id TEXT PRIMARY KEY, ts DOUBLE PRECISION NOT NULL, payload TEXT NOT NULL,
                btc_price_usd DOUBLE PRECISION, btc_hashprice_usd_ph_day DOUBLE PRECISION,
                btc_difficulty DOUBLE PRECISION, network_hashrate_eh DOUBLE PRECISION,
                eur_usd DOUBLE PRECISION, gpu_l40s_usd_hour DOUBLE PRECISION,
                gpu_l40s_power_kw DOUBLE PRECISION, gpu_utilization DOUBLE PRECISION,
                gpu_platform_fee DOUBLE PRECISION, austria_spot_eur_kwh DOUBLE PRECISION
            )"""]
            cols=["btc_price_usd","btc_hashprice_usd_ph_day","btc_difficulty","network_hashrate_eh","eur_usd","gpu_l40s_usd_hour","gpu_l40s_power_kw","gpu_utilization","gpu_platform_fee","austria_spot_eur_kwh"]
            statements.extend(f"ALTER TABLE market_snapshots ADD COLUMN IF NOT EXISTS {col} DOUBLE PRECISION" for col in cols)
            _ensure_postgres_schema_once(c,"market_snapshots",statements)
        else:
            c.execute("""CREATE TABLE IF NOT EXISTS market_snapshots(
                id TEXT PRIMARY KEY, ts REAL NOT NULL, payload TEXT NOT NULL,
                btc_price_usd REAL, btc_hashprice_usd_ph_day REAL,
                btc_difficulty REAL, network_hashrate_eh REAL,
                eur_usd REAL, gpu_l40s_usd_hour REAL,
                gpu_l40s_power_kw REAL, gpu_utilization REAL,
                gpu_platform_fee REAL, austria_spot_eur_kwh REAL
            )""")
            existing={row[1] for row in c.execute("PRAGMA table_info(market_snapshots)").fetchall()}
            cols=["btc_price_usd","btc_hashprice_usd_ph_day","btc_difficulty","network_hashrate_eh","eur_usd","gpu_l40s_usd_hour","gpu_l40s_power_kw","gpu_utilization","gpu_platform_fee","austria_spot_eur_kwh"]
            for col in cols:
                if col not in existing:
                    try: c.execute(f"ALTER TABLE market_snapshots ADD COLUMN {col} REAL")
                    except Exception: pass
            try: c.commit()
            except Exception: pass

    def require_market_admin(token):
        expected=os.getenv("SYNPORA_MARKET_ADMIN_TOKEN","").strip()
        if not expected or not token or not hmac.compare_digest(token,expected):
            raise HTTPException(403,"Market maintenance endpoint disabled or unauthorized")

    @app.post("/api/v1/market/backfill")
    def backfill_market(limit:int=365,x_market_token:str|None=Header(default=None,alias="X-SYNPORA-MARKET-TOKEN")):
        require_market_admin(x_market_token)
        import urllib.request
        url="https://pro.startmining.io/api/price-history"
        try:
            req=urllib.request.Request(url,headers={"User-Agent":"SYNPORA/1.0"})
            with urllib.request.urlopen(req,timeout=8) as r: data=json.loads(r.read().decode())
        except Exception as e:
            raise HTTPException(502,"Historical market source unavailable")
        rows=data if isinstance(data,list) else data.get("data",[])
        rows=rows[-min(limit,365):]
        c=init_db()
        _ensure_market_table(c)
        inserted=0
        for row in rows:
            if isinstance(row,dict):
                ts=row.get("timestamp") or row.get("time") or row.get("ts")
            else:
                ts=row[0] if len(row)>1 else None
            if ts:
                payload=json.dumps(row)
                try:
                    ts_value=float(ts)/1000 if float(ts)>1e11 else float(ts)
                    rowd=row if isinstance(row,dict) else {}
                    vals=(secrets.token_hex(12),ts_value,payload,rowd.get("btcPrice") or rowd.get("btc_price_usd"),
                          rowd.get("hashpriceUsd") or rowd.get("btc_hashprice_usd_ph_day"),
                          rowd.get("difficulty") or rowd.get("btc_difficulty"),
                          rowd.get("networkHashrate") or rowd.get("network_hashrate_eh"),
                          rowd.get("eur_usd") or 1.1205,rowd.get("gpu_l40s_usd_hour") or rowd.get("gpuHourlyUsd") or 1.09,
                          rowd.get("gpu_l40s_power_kw") or 0.35,rowd.get("gpu_utilization") or 0.70,
                          rowd.get("gpu_platform_fee") or 0.15,rowd.get("austria_spot_eur_kwh") or 0.2055)
                    c.execute("""INSERT INTO market_snapshots
                        (id,ts,payload,btc_price_usd,btc_hashprice_usd_ph_day,btc_difficulty,network_hashrate_eh,eur_usd,
                         gpu_l40s_usd_hour,gpu_l40s_power_kw,gpu_utilization,gpu_platform_fee,austria_spot_eur_kwh)
                        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",vals)
                    inserted+=1
                except Exception: pass
        try: c.commit()
        except Exception: pass
        return {"inserted":inserted,"requested":limit,"source":"Startmining price history"}

    def _ensure_learning_tables(c):
        if c.is_postgres:
            statements=[
                "CREATE TABLE IF NOT EXISTS decision_ledger(id TEXT PRIMARY KEY,farm_id TEXT NOT NULL,ts REAL NOT NULL,chosen TEXT NOT NULL,predicted_value REAL NOT NULL,confidence REAL NOT NULL,status TEXT NOT NULL,actual_value REAL,settled_at REAL,actual_best_value REAL,regret_eur_kwh REAL,energy_cost_eur_kwh REAL)",
                "ALTER TABLE decision_ledger ADD COLUMN IF NOT EXISTS actual_best_value REAL",
                "ALTER TABLE decision_ledger ADD COLUMN IF NOT EXISTS regret_eur_kwh REAL",
                "ALTER TABLE decision_ledger ADD COLUMN IF NOT EXISTS energy_cost_eur_kwh REAL",
            ]
            _ensure_postgres_schema_once(c,"decision_ledger",statements)
        else:
            c.execute("CREATE TABLE IF NOT EXISTS decision_ledger(id TEXT PRIMARY KEY,farm_id TEXT NOT NULL,ts REAL NOT NULL,chosen TEXT NOT NULL,predicted_value REAL NOT NULL,confidence REAL NOT NULL,status TEXT NOT NULL,actual_value REAL,settled_at REAL,actual_best_value REAL,regret_eur_kwh REAL,energy_cost_eur_kwh REAL)")
            for col in ("actual_best_value","regret_eur_kwh","energy_cost_eur_kwh"):
                try:
                    c.execute(f"ALTER TABLE decision_ledger ADD COLUMN {col} REAL")
                except Exception:
                    pass
            try: c.commit()
            except Exception: pass


    class RiskScenarioIn(BaseModel):
        energy_kwh: float=100
        energy_cost_eur_kwh: float=0.05
        btc_hashprice_usd_ph_day: float=39.64
        eur_usd: float=1.1205
        gpu_hourly_usd: float=1.09
        gpu_power_kw: float=0.35
        gpu_utilization: float=0.70
        gpu_platform_fee: float=0.15
        asic_efficiency_j_th: float=20.0
        btc_device_power_kw: float=3.5
        btc_facility_overhead_kw: float=0.0
        gpu_facility_overhead_kw: float=0.0
        battery_round_trip_efficiency: float=0.90
        battery_degradation_eur_kwh: float=0.015
        grid_export_fee_eur_kwh: float=0.0
        battery_value_eur_kwh: float=0.071
        grid_value_eur_kwh: float=0.055
        facility_overhead_kw: float=0.0
        gpu_capex_eur: float=0.0
        gpu_lifetime_years: float=5.0
        gpu_maintenance_eur_year: float=0.0
        gpu_uptime: float=0.98
        btc_capex_eur: float=0.0
        btc_lifetime_years: float=4.0
        btc_maintenance_eur_year: float=0.0
        btc_uptime: float=0.98
        pool_fee: float=0.02
        tax_rate: float=0.0
        scenarios: int=200
        seed: int=42
        shock_pct: float=0.20
        risk_aversion: float=0.75

    def _risk_metrics(values, base):
        if not values:
            return {"mean":0.0,"p05":0.0,"p10":0.0,"p50":0.0,"p90":0.0,
                    "expected_shortfall_p05":0.0,"downside":0.0,"volatility":0.0,
                    "probability_positive":0.0,"probability_negative":0.0}
        vals=sorted(float(v) for v in values)
        n=len(vals)
        mean=sum(vals)/n
        p=lambda q: vals[min(n-1,max(0,int((n-1)*q)))]
        variance=sum((v-mean)**2 for v in vals)/n
        tail_count=max(1,int(__import__("math").ceil(n*0.05)))
        tail_mean=sum(vals[:tail_count])/tail_count
        return {
            "mean":round(mean,6),"p05":round(p(.05),6),"p10":round(p(.10),6),
            "p50":round(p(.50),6),"p90":round(p(.90),6),
            "expected_shortfall_p05":round(tail_mean,6),
            "downside":round(max(0.0,base-p(.10)),6),
            "volatility":round(variance**0.5,6),
            "probability_positive":round(sum(v>0 for v in vals)/n,3),
            "probability_negative":round(sum(v<0 for v in vals)/n,3)
        }

    @app.post("/api/v1/farms/{farm_id}/risk-analysis")
    def risk_analysis(farm_id:str,x:RiskScenarioIn,authorization:str|None=Header(default=None)):
        uid=user(authorization); c=init_db()
        if not c.execute("SELECT 1 FROM synpora_saas_farms WHERE id=? AND user_id=?",(farm_id,uid)).fetchone():
            raise HTTPException(404,"Farm not found")
        import random
        rng=random.Random(int(x.seed))
        n=max(20,min(2000,int(x.scenarios)))
        shock=max(0.0,min(0.80,float(x.shock_pct)))
        base=_economics(x)
        strategy_values={k:[] for k in base}
        energy_shock=shock*0.65
        for _ in range(n):
            # Mean-one lognormal multipliers preserve the supplied expected price.
            # Preserve signed site tariffs too; negative prices must not be clamped away.
            btc=float(x.btc_hashprice_usd_ph_day)*rng.lognormvariate(-0.5*shock*shock,shock)
            gpu=float(x.gpu_hourly_usd)*rng.lognormvariate(-0.5*shock*shock,shock)
            energy=float(x.energy_cost_eur_kwh)*rng.lognormvariate(-0.5*energy_shock*energy_shock,energy_shock)
            s=x.model_copy(update={"energy_cost_eur_kwh":energy,
                         "btc_hashprice_usd_ph_day":btc,"gpu_hourly_usd":gpu})
            econ=_economics(s)
            for k,v in econ.items():
                strategy_values[k].append(float(v)*float(x.energy_kwh))
        base_net={k:float(v)*x.energy_kwh for k,v in base.items()}
        metrics={k:_risk_metrics(v,base_net[k]) for k,v in strategy_values.items()}
        av=max(0.0,min(1.0,float(x.risk_aversion)))
        scores={k:round((1-av)*metrics[k]["mean"]+av*metrics[k]["p05"],4) for k in metrics}
        ranked=sorted(metrics,key=lambda k:(scores[k],metrics[k]["p05"],metrics[k]["mean"]),reverse=True)
        robust=ranked[0] if ranked else None
        best_base=max(base,key=base.get)
        regret={k:round(max(0.0,base_net[best_base]-base_net[k]),4) for k in base}
        stress_cases=[]
        # "Energy price up" means higher cost to the site. For a negative tariff,
        # that moves the credit toward zero rather than making it more negative.
        energy_cost_up_50pct=(x.energy_cost_eur_kwh*1.50 if x.energy_cost_eur_kwh>=0
                              else x.energy_cost_eur_kwh*0.50)
        stress_updates=(
            ("btc_hashprice_down_35pct",{"btc_hashprice_usd_ph_day":x.btc_hashprice_usd_ph_day*0.65}),
            ("gpu_rate_down_30pct",{"gpu_hourly_usd":x.gpu_hourly_usd*0.70}),
            ("energy_price_up_50pct",{"energy_cost_eur_kwh":energy_cost_up_50pct}),
            ("combined_downside",{"btc_hashprice_usd_ph_day":x.btc_hashprice_usd_ph_day*0.65,
                "gpu_hourly_usd":x.gpu_hourly_usd*0.70,"energy_cost_eur_kwh":energy_cost_up_50pct,
                "eur_usd":x.eur_usd*1.10,"gpu_utilization":x.gpu_utilization*0.85})
        )
        for label,updates in stress_updates:
            stressed=x.model_copy(update=updates)
            values=_economics(stressed)
            winner=max(values,key=values.get)
            stress_cases.append({"scenario":label,"best_strategy":winner,
                "net_value_eur_kwh":{k:round(float(v),6) for k,v in values.items()},
                "best_value_eur_kwh":round(float(values[winner]),6)})
        risk_gate="loss_exposure" if robust and metrics[robust]["p05"]<0 else ("high_uncertainty" if robust and metrics[robust]["probability_positive"]<0.80 else "within_simulated_limits")
        return {
            "farm_id":farm_id,"samples":n,"seed":x.seed,"shock_pct":shock,
            "base_case":{"best":best_base,"net_eur":round(base_net[best_base],4),"values_eur_kwh":{k:round(v,6) for k,v in base.items()}},
            "strategies":metrics,"robust_strategy":robust,"base_case_strategy":best_base,
            "regret_vs_base_best_eur":regret,"risk_aversion":round(av,3),
            "risk_adjusted_score":scores,"stress_scenarios":stress_cases,
            "risk_gate":{"status":risk_gate,"basis":"simulated_p05_and_probability_positive",
                "note":"A scenario gate is a warning, not a guarantee; input assumptions and external data quality still matter."},
            "method":"deterministic_seeded_monte_carlo_lognormal_shocks_with_stress_tests",
            "cost_model":_economic_cost_model(x),
            "btc_mining_analysis":_btc_mining_metrics(x),
            "recommendation_only":True,"hardware_write":False
        }

    @app.post("/api/v1/farms/{farm_id}/decision-engine")
    def decision_engine(farm_id:str,x:RiskScenarioIn,authorization:str|None=Header(default=None)):
        uid=user(authorization); c=init_db()
        if not c.execute("SELECT 1 FROM synpora_saas_farms WHERE id=? AND user_id=?",(farm_id,uid)).fetchone():
            raise HTTPException(404,"Farm not found")
        # Unified decision layer: net economics + Monte-Carlo risk and regret.
        base=_economics(x)
        base_net={k:float(v)*x.energy_kwh for k,v in base.items()}
        risk_seed=int(x.seed); n=max(100,min(5000,int(x.scenarios))); rng=__import__("random").Random(risk_seed)
        shock=max(0.0,min(0.80,float(x.shock_pct)))
        energy_shock=shock*0.65
        samples=[]
        for _ in range(n):
            # Use the same mean-preserving shocks as risk-analysis, without changing
            # user-supplied equipment costs, uptime, fees, or signed site tariff.
            s=x.model_copy(update={
                "btc_hashprice_usd_ph_day":x.btc_hashprice_usd_ph_day*rng.lognormvariate(-0.5*shock*shock,shock),
                "gpu_hourly_usd":x.gpu_hourly_usd*rng.lognormvariate(-0.5*shock*shock,shock),
                "energy_cost_eur_kwh":x.energy_cost_eur_kwh*rng.lognormvariate(-0.5*energy_shock*energy_shock,energy_shock)})
            samples.append(_economics(s))
        av=max(0.0,min(1.0,float(x.risk_aversion)))
        ranked=[]
        for k in base:
            vals=sorted(float(v[k]) for v in samples); mean=sum(vals)/n; p05=vals[max(0,int(.05*n)-1)]
            wins=sum(1 for row in samples if max(row,key=row.get)==k)/n
            regret=sum(max(row.values())-row[k] for row in samples)/n
            score=(1-av)*mean+av*p05
            ranked.append({"strategy":k,"value_eur_kwh":round(base[k],6),"expected_eur_kwh":round(mean,6),"p05_eur_kwh":round(p05,6),"win_probability":round(wins,4),"expected_regret_eur_kwh":round(regret,6),"risk_score":round(score,6)})
        ranked.sort(key=lambda z:z["risk_score"],reverse=True)
        best=ranked[0]
        # Confidence is deliberately conservative until empirical decision history exists.
        empirical=0.55
        try:
            q=c.execute("SELECT confidence FROM decision_ledger WHERE farm_id=? AND status='settled' ORDER BY ts DESC LIMIT 24",(farm_id,)).fetchall()
            if q: empirical=max(0.50,min(0.95,sum(float(r[0]) for r in q)/len(q)))
        except Exception: pass
        confidence=max(0.50,min(0.95,0.55*best["win_probability"]+0.25*empirical+0.20*max(0.0,min(1.0,1/(1+best["expected_regret_eur_kwh"]*20)))))
        return {"farm_id":farm_id,"recommended":best["strategy"],"confidence":round(confidence,3),
                "decision":{"expected_value_eur_kwh":best["expected_eur_kwh"],"p05_eur_kwh":best["p05_eur_kwh"],"win_probability":best["win_probability"],"expected_regret_eur_kwh":best["expected_regret_eur_kwh"],"risk_score":best["risk_score"]},
                "ranking":ranked,"risk_aversion":round(av,3),"samples":n,"seed":risk_seed,
                "fallback":ranked[1]["strategy"] if len(ranked)>1 else None,
                "explanation":"Risk-adjusted choice from current economics plus seeded Monte-Carlo market shocks; no hardware action is executed.",
                "method":"unified_forecast_risk_regret_v1","cost_model":_economic_cost_model(x),
                "confidence_status":"uncalibrated_heuristic",
                "btc_mining_analysis":_btc_mining_metrics(x),
                "confidence_note":"This score is a model heuristic, not a statistically calibrated probability. Calibration requires sufficient settled decisions with verified actual outcomes.",
                "investment_gate":{"status":"not_investment_validated" if (float(getattr(x,"gpu_capex_eur",0.0))<=0 or float(getattr(x,"btc_capex_eur",0.0))<=0 or float(getattr(x,"gpu_maintenance_eur_year",0.0))<=0 or float(getattr(x,"btc_maintenance_eur_year",0.0))<=0) else "cost_inputs_present_but_realized_revenue_unverified",
                    "required":["hardware_capex","annual_maintenance","verified_realized_revenue","metered_all_in_energy_cost","uptime_and_utilization","tax_and_financing_costs"],
                    "realized_cashflow_validated":False},
                "recommendation_only":True,"hardware_write":False}

    @app.post("/api/v1/farms/{farm_id}/decision")
    def record_decision(farm_id:str,x:ScenarioIn,authorization:str|None=Header(default=None)):
        _validate_numeric_inputs(x)
        uid=user(authorization); c=init_db()
        if not c.execute("SELECT 1 FROM synpora_saas_farms WHERE id=? AND user_id=?",(farm_id,uid)).fetchone(): raise HTTPException(404,"Farm not found")
        _ensure_learning_tables(c)
        vals=_economics(x); chosen=max(vals,key=vals.get); did=secrets.token_hex(12)
        c.execute("INSERT INTO decision_ledger (id,farm_id,ts,chosen,predicted_value,confidence,status,actual_value,settled_at,energy_cost_eur_kwh) VALUES(?,?,?,?,?,?,?,?,?,?)",(did,farm_id,time.time(),chosen,vals[chosen],0.80,"open",None,None,float(x.energy_cost_eur_kwh)))
        try: c.commit()
        except Exception: pass
        return {"decision_id":did,"chosen":chosen,"predicted_value_eur_kwh":round(vals[chosen],6),"confidence":0.80,"status":"open"}

    @app.post("/api/v1/farms/{farm_id}/cashflow-evidence")
    def submit_cashflow_evidence(farm_id:str,x:CashflowEvidenceIn,authorization:str|None=Header(default=None)):
        """Store operator-submitted evidence without silently training or validating the model."""
        uid=user(authorization); c=init_db()
        if not c.execute("SELECT 1 FROM synpora_saas_farms WHERE id=? AND user_id=?",(farm_id,uid)).fetchone():
            raise HTTPException(404,"Farm not found")
        _ensure_learning_tables(c); _ensure_cashflow_evidence_table(c)
        decision=c.execute("SELECT id,chosen,status FROM decision_ledger WHERE id=? AND farm_id=?",
                           (x.decision_id,farm_id)).fetchone()
        if not decision:
            raise HTTPException(404,"Decision not found for this farm")
        if str(decision[2]) != "open":
            raise HTTPException(409,"Only open paper-trading decisions can receive cashflow evidence")
        import math
        numeric=(x.energy_kwh,x.energy_cost_total_eur,x.realized_revenue_eur,x.other_operating_costs_eur)
        if any(not math.isfinite(float(v)) for v in numeric):
            raise HTTPException(422,"Cashflow amounts must be finite")
        if x.energy_kwh <= 0 or x.energy_kwh > 1e9:
            raise HTTPException(422,"energy_kwh must be greater than zero and within supported range")
        if abs(x.energy_cost_total_eur)>1e9 or x.realized_revenue_eur<0 or x.realized_revenue_eur>1e9:
            raise HTTPException(422,"Energy cost or revenue is outside the supported range")
        if x.other_operating_costs_eur<0 or x.other_operating_costs_eur>1e9:
            raise HTTPException(422,"other_operating_costs_eur must be between zero and 1 billion")
        if c.execute("SELECT 1 FROM cashflow_evidence WHERE decision_id=? LIMIT 1",(x.decision_id,)).fetchone():
            raise HTTPException(409,"Cashflow evidence has already been submitted for this decision")
        allowed_sources={"utility_invoice_and_meter","gpu_payout_and_meter","pool_statement_and_meter","battery_or_grid_statement_and_meter","operator_attestation"}
        if x.source_type not in allowed_sources:
            raise HTTPException(422,"Unsupported source_type")
        for label,value in (("energy_meter_reference",x.energy_meter_reference),
                            ("revenue_statement_reference",x.revenue_statement_reference)):
            if not isinstance(value,str) or not 4<=len(value.strip())<=240:
                raise HTTPException(422,f"{label} must contain a reference between 4 and 240 characters")
        if len(x.notes)>2000:
            raise HTTPException(422,"notes must not exceed 2000 characters")
        for label,value in (("uptime",x.uptime),("utilization",x.utilization)):
            if value is not None and (not math.isfinite(float(value)) or not 0<=float(value)<=1):
                raise HTTPException(422,f"{label} must be between zero and one")
        try:
            from datetime import datetime, timezone
            start=datetime.fromisoformat(x.period_start.replace("Z","+00:00"))
            end=datetime.fromisoformat(x.period_end.replace("Z","+00:00"))
            if start.tzinfo is None or end.tzinfo is None or end<=start:
                raise ValueError()
        except (TypeError,ValueError,OverflowError):
            raise HTTPException(422,"period_start and period_end must be valid timezone-aware ISO-8601 timestamps with end after start")
        net=(x.realized_revenue_eur-x.energy_cost_total_eur-x.other_operating_costs_eur)/x.energy_kwh
        evidence_id=secrets.token_hex(16)
        c.execute("""INSERT INTO cashflow_evidence
            (id,farm_id,decision_id,submitted_at,period_start,period_end,energy_kwh,
             energy_cost_total_eur,realized_revenue_eur,other_operating_costs_eur,
             realized_net_eur_kwh,energy_meter_reference,revenue_statement_reference,
             source_type,uptime,utilization,notes,evidence_status)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (evidence_id,farm_id,x.decision_id,time.time(),x.period_start,x.period_end,
             float(x.energy_kwh),float(x.energy_cost_total_eur),float(x.realized_revenue_eur),
             float(x.other_operating_costs_eur),net,x.energy_meter_reference.strip(),
             x.revenue_statement_reference.strip(),x.source_type,x.uptime,x.utilization,
             x.notes.strip(),"pending_operator_review"))
        try: c.commit()
        except Exception: pass
        return {"evidence_id":evidence_id,"farm_id":farm_id,"decision_id":x.decision_id,
                "strategy":str(decision[1]),"realized_net_eur_kwh":round(net,6),
                "evidence_status":"pending_operator_review",
                "model_learning_updated":False,"decision_ledger_settled":False,
                "note":"Operator-submitted references are not independently verified. This record is excluded from model learning and investment validation until reviewed."}

    @app.get("/api/v1/farms/{farm_id}/cashflow-evidence")
    def list_cashflow_evidence(farm_id:str,authorization:str|None=Header(default=None)):
        uid=user(authorization); c=init_db()
        if not c.execute("SELECT 1 FROM synpora_saas_farms WHERE id=? AND user_id=?",(farm_id,uid)).fetchone():
            raise HTTPException(404,"Farm not found")
        _ensure_cashflow_evidence_table(c)
        rows=c.execute("""SELECT id,decision_id,submitted_at,period_start,period_end,energy_kwh,
            energy_cost_total_eur,realized_revenue_eur,other_operating_costs_eur,
            realized_net_eur_kwh,source_type,evidence_status
            FROM cashflow_evidence WHERE farm_id=? ORDER BY submitted_at DESC LIMIT 500""",(farm_id,)).fetchall()
        pending=sum(1 for row in rows if str(row[11])=="pending_operator_review")
        return {"farm_id":farm_id,"records":len(rows),"pending_operator_review":pending,
                "evidence":[{"evidence_id":row[0],"decision_id":row[1],"submitted_at":row[2],
                    "period_start":row[3],"period_end":row[4],"energy_kwh":row[5],
                    "energy_cost_total_eur":row[6],"realized_revenue_eur":row[7],
                    "other_operating_costs_eur":row[8],"realized_net_eur_kwh":round(float(row[9]),6),
                    "source_type":row[10],"evidence_status":row[11]} for row in rows],
                "model_learning_updated":False,"investment_validation":False}

    @app.post("/api/v1/market/snapshot")
    def market_snapshot(x_market_token:str|None=Header(default=None,alias="X-SYNPORA-MARKET-TOKEN")):
        require_market_admin(x_market_token)
        c=init_db()
        snap={"timestamp":time.time(),"btc_hashprice_usd_ph_day":39.6395,"eur_usd":1.1205,
              "gpu_l40s_usd_hour":1.09,"gpu_l40s_power_kw":0.35,
              "source":"manual_reference_snapshot",
              "data_quality":{"overall":"reference","settlement_basis":"reference_inputs",
                              "fields":{"btc_hashprice_usd_ph_day":"reference","eur_usd":"reference",
                                        "gpu_l40s_usd_hour":"reference","gpu_l40s_power_kw":"reference"}}}
        _ensure_market_table(c)
        vals=(secrets.token_hex(12),snap["timestamp"],json.dumps(snap),None,snap["btc_hashprice_usd_ph_day"],None,None,
              snap["eur_usd"],snap["gpu_l40s_usd_hour"],snap["gpu_l40s_power_kw"],0.70,0.15,None)
        c.execute("""INSERT INTO market_snapshots
            (id,ts,payload,btc_price_usd,btc_hashprice_usd_ph_day,btc_difficulty,network_hashrate_eh,eur_usd,
             gpu_l40s_usd_hour,gpu_l40s_power_kw,gpu_utilization,gpu_platform_fee,austria_spot_eur_kwh)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",vals)
        try: c.commit()
        except Exception: pass
        return snap

    @app.get("/api/v1/farms/{farm_id}/benchmark")
    def benchmark(farm_id:str,limit:int=500,authorization:str|None=Header(default=None)):
        uid=user(authorization); c=init_db()
        if not c.execute("SELECT 1 FROM synpora_saas_farms WHERE id=? AND user_id=?",(farm_id,uid)).fetchone():
            raise HTTPException(404,"Farm not found")
        _ensure_market_table(c)
        try:
            rows=list(c.execute("SELECT ts,payload FROM market_snapshots ORDER BY ts DESC, id DESC LIMIT ?",(max(1,min(limit,1000)),)).fetchall())
            # Select the newest bounded window, then evaluate it oldest-to-newest.
            rows.reverse()
        except Exception:
            rows=[]
        totals={k:0.0 for k in ("AI Compute","BTC Mining","Battery","Grid")}
        points=[]; excluded=0
        for row in rows:
            try:
                payload=json.loads(row[1] or "{}")
                if not isinstance(payload,dict) or not _snapshot_is_learning_eligible(payload):
                    excluded+=1
                    continue
                values={}
                valid=True
                for key in ("btc_hashprice_usd_ph_day","gpu_l40s_usd_hour","eur_usd","site_energy_cost_eur_kwh"):
                    try:
                        value=float(payload[key])
                        if not __import__("math").isfinite(value) or (value<=0 and key!="site_energy_cost_eur_kwh") or (key=="site_energy_cost_eur_kwh" and not -1.0<=value<=10.0):
                            valid=False; break
                        values[key]=value
                    except (KeyError,TypeError,ValueError):
                        valid=False; break
                if not valid:
                    excluded+=1
                    continue
                scenario=ScenarioIn(energy_kwh=100,
                    energy_cost_eur_kwh=values["site_energy_cost_eur_kwh"],
                    btc_hashprice_usd_ph_day=values["btc_hashprice_usd_ph_day"],
                    gpu_hourly_usd=values["gpu_l40s_usd_hour"],eur_usd=values["eur_usd"],
                    gpu_power_kw=float(payload.get("gpu_l40s_power_kw") or 0.35),
                    gpu_utilization=max(0.0,min(1.0,float(payload.get("gpu_utilization",0.70)))),
                    gpu_platform_fee=max(0.0,min(1.0,float(payload.get("gpu_platform_fee",0.15))))
                )
                economics=_economics(scenario)
                for name,value in economics.items():
                    totals[name]+=float(value)*scenario.energy_kwh
                winner=max(economics,key=economics.get)
                points.append({"timestamp":float(row[0]),"net_eur_per_100_kwh":{k:round(float(v)*100,2) for k,v in economics.items()},
                    "winner":winner,"source":payload.get("source","external_observation")})
            except (TypeError,ValueError,json.JSONDecodeError):
                excluded+=1
        count=len(points)
        return {"farm_id":farm_id,"points":points,"samples":count,"excluded_snapshots":excluded,
            "mean_net_eur_per_100_kwh":{k:round(v/count,2) if count else None for k,v in totals.items()},
            "ai_total_net_eur":round(totals["AI Compute"],2),"btc_total_net_eur":round(totals["BTC Mining"],2),
            "ai_delta_vs_btc_eur":round(totals["AI Compute"]-totals["BTC Mining"],2),
            "winner_share":round(sum(p["winner"]=="AI Compute" for p in points)/count,3) if count else None,
            "method":"provenance_gated_snapshot_benchmark",
            "warnings":["Only fully external snapshots are included; reference and mixed snapshots are excluded.",
                "This compares modeled economics at stored observations and is not a forward-looking backtest."],
            "recommendation_only":True,"hardware_write":False}

    @app.post("/api/v1/farms/{farm_id}/learning/settle")
    def settle_learning(farm_id:str,authorization:str|None=Header(default=None)):
        uid=user(authorization); c=init_db()
        if not c.execute("SELECT 1 FROM synpora_saas_farms WHERE id=? AND user_id=?",(farm_id,uid)).fetchone(): raise HTTPException(404,"Farm not found")
        settlement=_online_learning_update(c,farm_id)
        stats=_forecast_learning(c,farm_id)
        return {"farm_id":farm_id,**settlement,"learning":stats,"recommendation_only":True,"hardware_write":False}

    @app.get("/api/v1/farms/{farm_id}/learning/calibration")
    def learning_calibration(farm_id:str,authorization:str|None=Header(default=None)):
        uid=user(authorization); c=init_db()
        if not c.execute("SELECT 1 FROM synpora_saas_farms WHERE id=? AND user_id=?",(farm_id,uid)).fetchone(): raise HTTPException(404,"Farm not found")
        _ensure_learning_tables(c)
        rows=c.execute("SELECT chosen,predicted_value,actual_value,confidence FROM decision_ledger WHERE farm_id=? AND status='settled' AND actual_value IS NOT NULL ORDER BY ts DESC LIMIT 500",(farm_id,)).fetchall()
        by={}
        for r in rows:
            name=str(r[0]); by.setdefault(name,[]).append(r)
        result={}
        for name,items in by.items():
            errors=[abs(float(r[2])-float(r[1])) for r in items]
            hits=[1 if abs(float(r[2])-float(r[1]))<=max(0.01,abs(float(r[1]))*0.10) else 0 for r in items]
            mae=sum(errors)/len(errors)
            hit=sum(hits)/len(hits)
            # Confidence combines forecast hit-rate and normalized error.
            calibrated=max(0.50,min(0.98,0.45+0.40*hit+0.15*(1/(1+mae*10))))
            result[name]={"samples":len(items),"hit_rate":round(hit,3),"mae_eur_kwh":round(mae,6),"calibrated_confidence":round(calibrated,3)}
        overall=max(result.values(),key=lambda x:x["calibrated_confidence"])["calibrated_confidence"] if result else 0.70
        return {"farm_id":farm_id,"strategies":result,"overall_confidence":overall,"calibration_ready":len(rows)>=5}

    @app.get("/api/v1/farms/{farm_id}/decision-quality")
    def decision_quality(farm_id:str,authorization:str|None=Header(default=None)):
        uid=user(authorization); c=init_db()
        if not c.execute("SELECT 1 FROM synpora_saas_farms WHERE id=? AND user_id=?",(farm_id,uid)).fetchone():
            raise HTTPException(404,"Farm not found")
        _ensure_learning_tables(c)
        rows=c.execute("SELECT chosen,predicted_value,actual_value,actual_best_value,regret_eur_kwh,confidence FROM decision_ledger WHERE farm_id=? AND status='settled' AND actual_value IS NOT NULL ORDER BY ts",(farm_id,)).fetchall()
        if not rows:
            return {"farm_id":farm_id,"samples":0,"winner_accuracy":None,"avg_regret_eur_kwh":None,"p90_regret_eur_kwh":None,"confidence_calibration_gap":None,"status":"cold_start"}
        winner=sum(1 for r in rows if r[3] is not None and abs(float(r[2])-float(r[3]))<=1e-9)/len(rows)
        regrets=[max(0.0,float(r[4])) for r in rows if r[4] is not None]
        if not regrets:
            regrets=[max(0.0,float(r[3])-float(r[2])) for r in rows if r[3] is not None]
        regrets.sort()
        p90=regrets[min(len(regrets)-1,int((len(regrets)-1)*.90))] if regrets else None
        confidence_gap=None
        pairs=[(float(r[5]),1.0 if (r[3] is not None and abs(float(r[2])-float(r[3]))<=1e-9) else 0.0) for r in rows if r[5] is not None and r[3] is not None]
        if pairs: confidence_gap=sum(a-b for a,b in pairs)/len(pairs)
        chosen_strategies={str(r[0]) for r in rows if r[0] is not None}
        selection_information=("low_information_single_strategy_dominance"
                               if len(chosen_strategies)<2 else "multi_strategy_observations")
        status=("learning" if len(rows)<24 else
                ("low_information_single_strategy_dominance" if len(chosen_strategies)<2 else "validated"))
        return {"farm_id":farm_id,"samples":len(rows),"winner_accuracy":round(winner,3),
                "avg_regret_eur_kwh":round(sum(regrets)/len(regrets),6) if regrets else 0.0,
                "p90_regret_eur_kwh":round(p90,6) if p90 is not None else 0.0,
                "confidence_calibration_gap":round(confidence_gap,3) if confidence_gap is not None else None,
                "distinct_strategies_selected":len(chosen_strategies),
                "selection_information":selection_information,
                "status":status,
                "recommendation_only":True}
    
    @app.get("/api/v1/farms/{farm_id}/model-score")
    def model_score(farm_id:str,authorization:str|None=Header(default=None)):
        uid=user(authorization); c=init_db()
        if not c.execute("SELECT 1 FROM synpora_saas_farms WHERE id=? AND user_id=?",(farm_id,uid)).fetchone(): raise HTTPException(404,"Farm not found")
        _ensure_learning_tables(c)
        rows=c.execute("SELECT chosen,predicted_value,actual_value FROM decision_ledger WHERE farm_id=? AND status='settled' AND actual_value IS NOT NULL",(farm_id,)).fetchall()
        if not rows: return {"samples":0,"score":0.0,"status":"cold_start"}
        mae=sum(abs(float(r[2])-float(r[1])) for r in rows)/len(rows)
        directional=sum(1 for r in rows if abs(float(r[2])-float(r[1]))<=max(0.01,abs(float(r[1]))*0.10))/len(rows)
        score=max(0,min(100,50*directional+50*(1/(1+mae*10))))
        return {"samples":len(rows),"mae_eur_kwh":round(mae,6),"forecast_hit_rate":round(directional,3),"score":round(score,1),"status":"learning"}

    @app.get("/api/v1/farms/{farm_id}/learning")
    def learning_status(farm_id:str,authorization:str|None=Header(default=None)):
        uid=user(authorization); c=init_db()
        if not c.execute("SELECT 1 FROM synpora_saas_farms WHERE id=? AND user_id=?",(farm_id,uid)).fetchone(): raise HTTPException(404,"Farm not found")
        _ensure_learning_tables(c)
        rows=c.execute("SELECT status,predicted_value,actual_value,confidence FROM decision_ledger WHERE farm_id=? ORDER BY ts DESC LIMIT 500",(farm_id,)).fetchall()
        settled=[r for r in rows if r[0]=="settled" and r[2] is not None]
        mae=sum(abs(float(r[2])-float(r[1])) for r in settled)/len(settled) if settled else None
        return {"farm_id":farm_id,"samples":len(rows),"settled":len(settled),"open":sum(1 for r in rows if r[0]=="open"),"mae_eur_kwh":round(mae,6) if mae is not None else None,"learning_ready":len(settled)>=5,"recommendation_only":True}

    @app.get("/api/v1/market/history")
    def market_history(limit:int=100, compact:bool=False):
        # Full payload history stays capped at 500. Compact, provenance-preserving
        # market history can return 10,000 rows for longer-horizon validation.
        bounded_limit=max(1,min(int(limit),10000 if compact else 500))
        c=init_db()
        try:
            rows=c.execute("SELECT ts,payload FROM market_snapshots ORDER BY ts DESC LIMIT ?",(bounded_limit,)).fetchall()
        except Exception:
            rows=[]
        result=[]
        history_included=False
        required=("btc_hashprice_usd_ph_day","gpu_l40s_usd_hour","eur_usd")
        optional=("gpu_l40s_power_kw","gpu_utilization","gpu_platform_fee","btc_price_usd","btc_difficulty","network_hashrate_eh")
        for row in rows:
            try:
                payload=json.loads(row[1]) if row[1] else None
            except (TypeError,ValueError,json.JSONDecodeError):
                payload=None
            if compact and isinstance(payload,dict):
                quality=payload.get("data_quality")
                fields=quality.get("fields",{}) if isinstance(quality,dict) else {}
                compact_payload={key:payload.get(key) for key in required+optional}
                compact_payload["data_quality"]={"fields":{
                    key:fields.get(key) for key in required+optional
                } if isinstance(fields,dict) else {}}
                # Preserve the bounded daily Mempool series in compact history so
                # the independent validator can reconstruct the same time-safe proxy.
                candidate_history=payload.get("network_hashrate_history",[])
                if candidate_history and not history_included:
                    compact_payload["network_hashrate_history"]=candidate_history
                    compact_payload["network_hashrate_history_source"]=payload.get("network_hashrate_history_source")
                    history_included=True
                else:
                    compact_payload["network_hashrate_history"]=[]
                    compact_payload["network_hashrate_history_source"]=None
                payload=compact_payload
            result.append({"timestamp":row[0],"data":payload,"payload_valid":isinstance(payload,dict)})
        return result

    class PortfolioIn(BaseModel):
        energy_kwh: float=100
        horizon_hours: float=1
        energy_cost_eur_kwh: float=0.05
        btc_hashprice_usd_ph_day: float=38.75
        eur_usd: float=1.1205
        gpu_hourly_usd: float=1.09
        gpu_utilization: float=0.70
        gpu_platform_fee: float=0.15
        asic_efficiency_j_th: float=20.0
        btc_device_power_kw: float=3.5
        btc_facility_overhead_kw: float=0.0
        btc_uptime: float=0.98
        pool_fee: float=0.02
        btc_capex_eur: float=0.0
        btc_lifetime_years: float=4.0
        btc_maintenance_eur_year: float=0.0

    @app.post("/api/v1/farms/{farm_id}/portfolio-optimize")
    def portfolio_optimize(farm_id:str,x:PortfolioIn,authorization:str|None=Header(default=None)):
        uid=user(authorization); c=init_db()
        if not c.execute("SELECT 1 FROM synpora_saas_farms WHERE id=? AND user_id=?",(farm_id,uid)).fetchone(): raise HTTPException(404,"Farm not found")
        assets=[dict(r) for r in c.execute("SELECT id,name,kind,power_kw FROM synpora_saas_assets WHERE farm_id=? ORDER BY created_at",(farm_id,)).fetchall()]
        candidates=[]
        for a in assets:
            kind=a["kind"].upper(); power=max(float(a["power_kw"] or 0),0.01)
            if kind=="GPU":
                value=(x.gpu_hourly_usd/x.eur_usd)*x.gpu_utilization*(1-x.gpu_platform_fee)/power
                candidates.append({"asset_id":a["id"],"asset":a["name"],"kind":"GPU","value_eur_kwh":value,"capacity_kwh":power*x.horizon_hours})
            elif kind=="BTC":
                device_power=power
                overhead=max(0.0,float(x.btc_facility_overhead_kw))
                site_power=device_power+overhead
                uptime=max(0.0,min(1.0,float(x.btc_uptime)))
                pool_fee=max(0.0,min(0.99,float(x.pool_fee)))
                efficiency=max(0.01,float(x.asic_efficiency_j_th))
                value=((x.btc_hashprice_usd_ph_day/max(float(x.eur_usd),0.01))/(efficiency*24.0)
                       *(device_power/site_power)*(1.0-pool_fee))
                fixed=(max(0.0,float(x.btc_capex_eur))/max(0.01,float(x.btc_lifetime_years))
                       +max(0.0,float(x.btc_maintenance_eur_year)))/(site_power*8760.0*max(uptime,0.01))
                candidates.append({"asset_id":a["id"],"asset":a["name"],"kind":"BTC",
                    "value_eur_kwh":value,"energy_cost_factor":uptime,
                    "fixed_cost_eur_kwh":fixed,"capacity_kwh":site_power*x.horizon_hours*uptime,
                    "effective_hashrate_th_s":device_power*1000.0/efficiency})
        candidates.sort(key=lambda z:z["value_eur_kwh"]-x.energy_cost_eur_kwh*z.get("energy_cost_factor",1.0)-z.get("fixed_cost_eur_kwh",0.0),reverse=True)
        remaining=max(0,x.energy_kwh); allocation=[]
        for a in candidates:
            kwh=min(remaining,a["capacity_kwh"])
            if kwh>0:
                net_per_kwh=(a["value_eur_kwh"]-x.energy_cost_eur_kwh*a.get("energy_cost_factor",1.0)-a.get("fixed_cost_eur_kwh",0.0))
                allocation.append({**a,"allocated_kwh":round(kwh,3),"net_eur":round(net_per_kwh*kwh,2)})
                remaining-=kwh
        grid_value=0.055
        if remaining>0:
            allocation.append({"asset_id":None,"asset":"Grid/Unallocated","kind":"GRID","value_eur_kwh":grid_value,"capacity_kwh":remaining,"allocated_kwh":round(remaining,3),"net_eur":round((grid_value-x.energy_cost_eur_kwh)*remaining,2)})
        total=sum(a["net_eur"] for a in allocation)
        return {"farm_id":farm_id,"energy_kwh":x.energy_kwh,"horizon_hours":x.horizon_hours,"allocation":allocation,
                "unallocated_kwh":round(max(0,remaining),3),"total_net_eur":round(total,2),
                "objective":"maximize_net_value","recommendation_only":True,"hardware_write":False}

    class DispatchIn(BaseModel):
        horizon_hours: int=24
        interval_hours: float=1
        energy_cost_eur_kwh: float=0.05
        pv_kwh: float=0
        battery_soc_pct: float=50
        battery_capacity_kwh: float=100
        battery_reserve_pct: float=20
        battery_power_kw: float=100.0
        battery_charge_efficiency: float=0.95
        battery_discharge_efficiency: float=0.95
        battery_value_eur_kwh: float=0.071
        battery_degradation_eur_kwh: float=0.015
        battery_round_trip_efficiency: float=0.90
        grid_value_eur_kwh: float=0.055
        grid_export_fee_eur_kwh: float=0.0
        btc_hashprice_usd_ph_day: float=38.75
        eur_usd: float=1.1205
        gpu_hourly_usd: float=1.09
        gpu_utilization: float=0.70
        gpu_platform_fee: float=0.15
        asic_efficiency_j_th: float=20.0
        btc_device_power_kw: float=3.5
        btc_facility_overhead_kw: float=0.0
        gpu_facility_overhead_kw: float=0.0
        facility_overhead_kw: float=0.0

    def _optional_external_market_value(payload,key):
        try:
            quality=payload.get("data_quality",{})
            fields=quality.get("fields",{}) if isinstance(quality,dict) else {}
            field=fields.get(key,{}) if isinstance(fields,dict) else {}
            value=float(payload.get(key))
            age=float(field.get("age_seconds"))
            if (not math.isfinite(value) or value<=0 or not isinstance(field,dict)
                    or field.get("source")!="external" or field.get("available") is not True
                    or not math.isfinite(age) or age < -60 or age > 900):
                return None
            return value
        except (TypeError,ValueError,OverflowError):
            return None

    def _optional_external_market_observed_at(payload,key,timestamp):
        import math
        try:
            quality=payload.get("data_quality",{})
            fields=quality.get("fields",{}) if isinstance(quality,dict) else {}
            field=fields.get(key,{}) if isinstance(fields,dict) else {}
            if (not isinstance(field,dict) or field.get("source")!="external"
                    or field.get("available") is not True):
                return None
            observed=field.get("observed_at")
            if observed is None:
                observed=float(timestamp)-float(field.get("age_seconds"))
            observed=float(observed)
            return observed if math.isfinite(observed) and observed>0 else None
        except (TypeError,ValueError,OverflowError):
            return None

    def _daily_network_hashrate_at(history_points, timestamp):
        # Mempool timestamps each daily bucket at its END (UTC midnight).
        # The timestamp itself is therefore the first safe availability time.
        import math
        eligible=[]
        for point in history_points:
            try:
                available_at=float(point["timestamp"])
                value=float(point["hashrate_eh"])
                age=float(timestamp)-available_at
                if (math.isfinite(available_at) and math.isfinite(value) and value>0
                        and 0.0<=age<=36.0*3600.0):
                    eligible.append((available_at,value))
            except (KeyError,TypeError,ValueError,OverflowError):
                continue
        return max(eligible,key=lambda item:item[0])[1] if eligible else None

    def _eligible_market_rows(c, limit=168, include_ts=False, require_site_tariff=True):
        # Site tariffs are required for realized economic labels, but not for
        # forecasting globally sourced BTC hashprice and GPU marketplace prices.
        # The user's own tariff is supplied separately to the dispatch calculation.
        raw=c.execute("SELECT ts,payload,btc_hashprice_usd_ph_day,gpu_l40s_usd_hour,austria_spot_eur_kwh FROM market_snapshots ORDER BY ts DESC LIMIT ?",(int(limit),)).fetchall()
        parsed=[]
        history_points=[]
        for row in raw:
            try:
                payload=json.loads(row[1])
            except Exception:
                continue
            parsed.append((row,payload))
            if not history_points:
                candidate=payload.get("network_hashrate_history",[])
                if isinstance(candidate,list):
                    for point in candidate:
                        if isinstance(point,dict):
                            try:
                                stamp=float(point.get("timestamp"))
                                value=float(point.get("hashrate_eh"))
                                if (point.get("provider")=="Mempool.space live network hashrate API"
                                        and math.isfinite(stamp) and stamp>0 and math.isfinite(value) and value>0):
                                    history_points.append({"timestamp":stamp,"hashrate_eh":value})
                            except (TypeError,ValueError,OverflowError):
                                continue

        rows=[]
        for row,payload in parsed:
            if require_site_tariff:
                if not _snapshot_is_learning_eligible(payload):
                    continue
            elif not _snapshot_is_market_ready(payload):
                continue
            site_energy=None
            try:
                site_energy=float(payload["site_energy_cost_eur_kwh"])
            except (KeyError,TypeError,ValueError):
                if require_site_tariff:
                    continue
            network_hashrate=_optional_external_market_value(payload,"network_hashrate_eh")
            network_source="network_hashrate" if network_hashrate is not None else "unavailable"
            if network_hashrate is None and history_points:
                network_hashrate=_daily_network_hashrate_at(history_points,float(row[0]))
                if network_hashrate is not None:
                    network_source="mempool_daily_hashrate_history"
            values=(row[0],row[2],row[3],site_energy,
                    _optional_external_market_value(payload,"btc_price_usd"),
                    network_hashrate,
                    _optional_external_market_value(payload,"btc_difficulty"),
                    network_source)
            btc_observed_at=_optional_external_market_observed_at(
                payload,"btc_hashprice_usd_ph_day",float(row[0]))
            gpu_observed_at=_optional_external_market_observed_at(
                payload,"gpu_l40s_usd_hour",float(row[0]))
            rows.append((values,btc_observed_at,gpu_observed_at))
        # SQL fetches the newest bounded window; restore chronological order before
        # fitting or evaluating any forward-looking model.
        rows.reverse()
        # Do not count repeated cached quotes or out-of-order provider snapshots as
        # independent training observations. Keep only jointly advancing BTC/GPU data.
        deduped=[]
        last_btc_observed_at=None
        last_gpu_observed_at=None
        for values,btc_observed_at,gpu_observed_at in rows:
            if (btc_observed_at is None or gpu_observed_at is None
                    or (last_btc_observed_at is not None and btc_observed_at<=last_btc_observed_at)
                    or (last_gpu_observed_at is not None and gpu_observed_at<=last_gpu_observed_at)):
                continue
            deduped.append(values if include_ts else values[1:])
            last_btc_observed_at=btc_observed_at
            last_gpu_observed_at=gpu_observed_at
        return deduped

    def _adaptive_model_weights(c, series_key):
        # Calibrate weights with rolling-origin errors from the same 48-observation
        # feature window used by _ensemble_forecast. The previous implementation
        # fitted weights on a long-window mean/slope but applied them to a different
        # short-window mean/slope at inference time.
        rows=_eligible_market_rows(c,168,include_ts=True,require_site_tariff=False)
        idx={"btc":1,"gpu":2,"energy":3}[series_key]
        y=[float(r[idx]) for r in rows if r[idx] is not None]
        if len(y)<24:
            return {"recent_mean":0.0,"last_value":1.0,"trend":0.0}
        errors={"recent_mean":[],"last_value":[],"trend":[]}
        first=max(8,len(y)-48)
        for target_idx in range(first,len(y)):
            history=y[max(0,target_idx-48):target_idx]
            mean=sum(history)/len(history)
            last=history[-1]
            slope=(history[-1]-history[0])/(len(history)-1) if len(history)>1 else 0.0
            predictions={"recent_mean":mean,"last_value":last,"trend":last+slope}
            for name,prediction in predictions.items():
                errors[name].append(abs(y[target_idx]-prediction))
        maes={name:sum(values)/len(values) for name,values in errors.items() if values}
        if not maes or "last_value" not in maes:
            return {"recent_mean":0.0,"last_value":1.0,"trend":0.0}
        best=min(maes,key=maes.get)
        # Never take model risk unless a candidate beats persistence by at least
        # 5% on rolling-origin validation. Otherwise use the no-change baseline.
        if best=="last_value" or maes[best]>=maes["last_value"]*0.95:
            best="last_value"
        return {name:(1.0 if name==best else 0.0)
                for name in ("recent_mean","last_value","trend")}

    def _horizon_candidate_values(values, origin, sample_steps, interval_seconds):
        """Build forecast features from elapsed-time windows, never raw row counts."""
        import math
        import statistics
        if not values or origin < 0 or origin >= len(values):
            return {}
        interval=max(1.0,float(interval_seconds))
        period_24h=max(1,int(round(24.0*3600.0/interval)))
        period_168h=max(1,int(round(168.0*3600.0/interval)))
        recent_steps=max(2,int(round(48.0*3600.0/interval)))
        daily_steps=max(2,period_24h)
        lookback=max(period_168h,recent_steps,daily_steps)
        history=values[max(0,origin-lookback+1):origin+1]
        if not history:
            return {}
        recent=history[-min(len(history),recent_steps):]
        daily=history[-min(len(history),daily_steps):]
        last=float(values[origin])
        def ewma(series,alpha):
            value=float(series[0])
            for item in series[1:]:
                value=alpha*float(item)+(1.0-alpha)*value
            return value
        def seasonal(period):
            # Use the most recent prior occurrence at the same phase. For horizons
            # longer than one period, subtract enough whole periods to stay <= origin.
            lag=((max(1,int(sample_steps))+period-1)//period)*period
            index=origin+int(sample_steps)-lag
            return float(values[index]) if 0<=index<=origin else last
        slope=(float(recent[-1])-float(recent[0]))/(len(recent)-1) if len(recent)>1 else 0.0
        decay_steps=max(1.0,6.0*3600.0/interval)
        damped_steps=decay_steps*(1.0-math.exp(-max(1.0,float(sample_steps))/decay_steps))
        return {
            "recent_mean":statistics.fmean(float(v) for v in recent),
            "last_value":last,
            "trend":last+slope*damped_steps,
            "mean_24":statistics.fmean(float(v) for v in daily),
            "median_24":statistics.median(float(v) for v in daily),
            "seasonal_24h":seasonal(period_24h),
            "seasonal_168h":seasonal(period_168h),
            "ewma_02":ewma(recent,0.2),
            "ewma_05":ewma(recent,0.5),
        }

    def _horizon_candidate_values(values, origin, sample_steps, interval_seconds):
        """Build forecast features from elapsed-time windows, never raw row counts."""
        import math
        import statistics
        if not values or origin < 0 or origin >= len(values):
            return {}
        interval=max(1.0,float(interval_seconds))
        period_24h=max(1,int(round(24.0*3600.0/interval)))
        period_168h=max(1,int(round(168.0*3600.0/interval)))
        recent_steps=max(2,int(round(48.0*3600.0/interval)))
        daily_steps=max(2,period_24h)
        lookback=max(period_168h,recent_steps,daily_steps)
        history=values[max(0,origin-lookback+1):origin+1]
        if not history:
            return {}
        recent=history[-min(len(history),recent_steps):]
        daily=history[-min(len(history),daily_steps):]
        last=float(values[origin])
        def ewma(series,alpha):
            value=float(series[0])
            for item in series[1:]:
                value=alpha*float(item)+(1.0-alpha)*value
            return value
        def seasonal(period):
            lag=((max(1,int(sample_steps))+period-1)//period)*period
            index=origin+int(sample_steps)-lag
            return float(values[index]) if 0<=index<=origin else last
        slope=(float(recent[-1])-float(recent[0]))/(len(recent)-1) if len(recent)>1 else 0.0
        decay_steps=max(1.0,6.0*3600.0/interval)
        damped_steps=decay_steps*(1.0-math.exp(-max(1.0,float(sample_steps))/decay_steps))
        return {
            "recent_mean":statistics.fmean(float(v) for v in recent),
            "last_value":last,
            "trend":last+slope*damped_steps,
            "mean_24":statistics.fmean(float(v) for v in daily),
            "median_24":statistics.median(float(v) for v in daily),
            "seasonal_24h":seasonal(period_24h),
            "seasonal_168h":seasonal(period_168h),
            "ewma_02":ewma(recent,0.2),
            "ewma_05":ewma(recent,0.5),
        }

    def _btc_price_network_candidate(hashprice_values, price_values, network_values,
                                      origin, sample_steps, interval_seconds, network_damping=0.25):
        """Structural hashprice candidate from BTC price and network difficulty/hashrate."""
        import math
        interval=max(1.0,float(interval_seconds))
        recent_steps=max(2,int(round(48.0*3600.0/interval)))
        start=max(0,origin-recent_steps+1)
        price_history=price_values[start:origin+1]
        network_history=network_values[start:origin+1]
        if (len(price_history)<2 or len(network_history)<2
                or any(v is None or not math.isfinite(float(v)) or float(v)<=0 for v in price_history)
                or any(v is None or not math.isfinite(float(v)) or float(v)<=0 for v in network_history)):
            return None
        horizon_hours=max(0.0,float(sample_steps)*interval/3600.0)
        price_damped_hours=min(horizon_hours,24.0)*0.25
        network_damped_hours=min(horizon_hours,24.0)*max(0.0,min(1.0,float(network_damping)))
        def damped(series,damped_hours):
            logs=[math.log(float(v)) for v in series]
            elapsed_hours=max(1e-9,(len(logs)-1)*interval/3600.0)
            slope=(logs[-1]-logs[0])/elapsed_hours
            return math.exp(max(-50.0,min(50.0,logs[-1]+slope*damped_hours)))
        predicted_price=damped(price_history,price_damped_hours)
        predicted_network=damped(network_history,network_damped_hours)
        current_price=float(price_values[origin])
        current_network=float(network_values[origin])
        current_hashprice=float(hashprice_values[origin])
        if min(current_price,current_network,predicted_price,predicted_network)<=0:
            return None
        return max(0.0,current_hashprice*(predicted_price/current_price)*(current_network/predicted_network))

    def _adaptive_horizon_weights(values, sample_steps, interval_seconds=300.0,
                                  log_scale=False, btc_price_values=None, network_values=None):
        import math
        import statistics
        direct_names=("recent_mean","last_value","trend","mean_24","median_24",
                      "seasonal_24h","seasonal_168h","ewma_02","ewma_05")
        exogenous_ready=(btc_price_values is not None and network_values is not None
            and len(btc_price_values)==len(values) and len(network_values)==len(values)
            and all(v is not None and math.isfinite(float(v)) and float(v)>0 for v in btc_price_values)
            and all(v is not None and math.isfinite(float(v)) and float(v)>0 for v in network_values))
        structural_names=("btc_price_network_structural","btc_price_trend_network_hold")
        names=direct_names+(structural_names if exogenous_ready else ())
        fallback={name:(1.0 if name=="last_value" else 0.0) for name in names}
        interval=max(1.0,float(interval_seconds))
        # Non-seasonal candidates need 48h of context; the 168h seasonal
        # candidate remains a persistence fallback until a full week exists.
        minimum_feature_history_steps=max(2,int(round(48.0*3600.0/interval)))
        origin_stride=max(1,math.ceil(sample_steps/8))  # at most eight overlapping forecast windows per horizon
        minimum_training_origins=32  # 24 fit origins plus 8 chronological holdout origins
        if sample_steps<1 or len(values)<minimum_feature_history_steps+sample_steps+minimum_training_origins*origin_stride:
            return fallback
        model_values=[math.log(max(float(v),1e-12)) for v in values] if log_scale else [float(v) for v in values]
        errors={name:[] for name in names}
        first=max(minimum_feature_history_steps-1,len(values)-sample_steps-120*origin_stride)
        for origin in range(first,len(values)-sample_steps,origin_stride):
            candidates=_horizon_candidate_values(model_values,origin,sample_steps,interval)
            if log_scale:
                candidates={name:math.exp(max(-50.0,min(50.0,value))) for name,value in candidates.items()}
            if exogenous_ready:
                structural=_btc_price_network_candidate(
                    values,btc_price_values,network_values,origin,sample_steps,interval,
                    network_damping=0.25)
                network_hold=_btc_price_network_candidate(
                    values,btc_price_values,network_values,origin,sample_steps,interval,
                    network_damping=0.0)
                if structural is not None:
                    candidates["btc_price_network_structural"]=structural
                if network_hold is not None:
                    candidates["btc_price_trend_network_hold"]=network_hold
            actual=float(values[origin+sample_steps])
            for name in names:
                # Keep every candidate's error vector aligned to identical OOS origins.
                # Missing candidate values are a hard rejection, not a reason to
                # shift subsequent errors against different persistence targets.
                prediction=candidates.get(name)
                errors[name].append(
                    abs(actual-prediction)
                    if prediction is not None and math.isfinite(float(prediction))
                    else float("inf")
                )
        count=len(errors["last_value"])
        split=int(count*0.75)
        if split<24 or count-split<8:
            return fallback
        train_maes={name:statistics.fmean(series[:split]) for name,series in errors.items()}
        best=min(train_maes,key=train_maes.get)
        if best!="last_value":
            baseline=errors["last_value"][split:]
            candidate=errors[best][split:]
            baseline_mae=statistics.fmean(baseline)
            candidate_mae=statistics.fmean(candidate)
            skill=1.0-candidate_mae/baseline_mae if baseline_mae>1e-12 else None
            block_size=max(1,len(candidate)//4)
            stable=True
            for block in range(4):
                start=block*block_size
                end=len(candidate) if block==3 else min(len(candidate),(block+1)*block_size)
                if end<=start or statistics.fmean(candidate[start:end])>=statistics.fmean(baseline[start:end]):
                    stable=False
                    break
            if skill is None or skill<0.05 or not stable:
                best="last_value"
        return {name:(1.0 if name==best else 0.0) for name in names}

    def _ensemble_forecast(c, series_key, horizon, fallback):
        import math
        import statistics
        rows=_eligible_market_rows(c,10000,include_ts=True,require_site_tariff=False)
        idx={"btc":1,"gpu":2,"energy":3}[series_key]
        valid=[r for r in rows if r[idx] is not None]
        y=[float(r[idx]) for r in valid]
        if not y:
            return [fallback]*horizon,{"method":"unverified_fallback"}
        timestamps=[float(r[0]) for r in valid]
        gaps=[timestamps[i]-timestamps[i-1] for i in range(1,len(timestamps))
              if timestamps[i]>timestamps[i-1]]
        interval_seconds=statistics.median(gaps) if gaps else 300.0
        if interval_seconds<=0:
            interval_seconds=300.0
        log_scale=series_key=="btc"
        price_values=[r[4] for r in valid] if series_key=="btc" else None
        network_values=None
        network_source="unavailable"
        if series_key=="btc":
            hashrate=[r[5] for r in valid]
            difficulty=[r[6] for r in valid]
            hashrate_sources=[r[7] if len(r)>7 else "unavailable" for r in valid]
            network_values,network_source=_select_btc_network_proxy(
                hashrate,difficulty,hashrate_sources)
        model_values=[math.log(max(v,1e-12)) for v in y] if log_scale else y
        weights_by_horizon={}
        training_ready_by_horizon={}
        out=[]
        minimum_feature_history_steps=max(2,int(round(48.0*3600.0/interval_seconds)))
        for h in range(1,horizon+1):
            sample_steps=max(1,round((h*3600.0)/interval_seconds))
            minimum_training_origins=32
            minimum_history=minimum_feature_history_steps+sample_steps+minimum_training_origins*max(1,math.ceil(sample_steps/8))
            training_ready_by_horizon[str(h)]=len(y)>=minimum_history
            weights=_adaptive_horizon_weights(y,sample_steps,interval_seconds,log_scale=log_scale,
                btc_price_values=price_values,network_values=network_values)
            candidates=_horizon_candidate_values(model_values,len(y)-1,sample_steps,interval_seconds)
            if log_scale:
                candidates={name:math.exp(max(-50.0,min(50.0,value))) for name,value in candidates.items()}
            if price_values is not None and network_values is not None:
                structural=_btc_price_network_candidate(y,price_values,network_values,
                    len(y)-1,sample_steps,interval_seconds,network_damping=0.25)
                network_hold=_btc_price_network_candidate(y,price_values,network_values,
                    len(y)-1,sample_steps,interval_seconds,network_damping=0.0)
                if structural is not None:
                    candidates["btc_price_network_structural"]=structural
                if network_hold is not None:
                    candidates["btc_price_trend_network_hold"]=network_hold
            pred=sum(weights[name]*candidates.get(name,y[-1]) for name in weights)
            out.append(max(0.0,pred))
            weights_by_horizon[str(h)]=weights
        return out,{"method":"elapsed_time_horizon_specific_rolling_origin",
                    "sample_interval_seconds":round(interval_seconds,2),
                    "history_observations":len(y),"history_hours":round(len(y)*interval_seconds/3600.0,2),
                     "training_ready_by_horizon":training_ready_by_horizon,
                     "minimum_training_origins":32,
                    "btc_log_scale":log_scale,
                    "btc_exogenous_fields_used":bool(price_values is not None and network_values is not None
                        and all(v is not None and float(v)>0 for v in price_values)
                        and all(v is not None and float(v)>0 for v in network_values)),
                    "btc_network_proxy_source":network_source if series_key=="btc" else None,
                    "weights_by_horizon":weights_by_horizon}

    def _model_select(c):
        rows=_eligible_market_rows(c,168,include_ts=True,require_site_tariff=False)
        result={}
        for name,idx in (("btc",1),("gpu",2),("energy",3)):
            y=[float(r[idx]) for r in rows if r[idx] is not None]
            errors={"recent_mean":[],"last_value":[],"trend":[]}
            first=max(8,len(y)-48)
            for target_idx in range(first,len(y)):
                history=y[max(0,target_idx-48):target_idx]
                mean=sum(history)/len(history)
                last=history[-1]
                slope=(history[-1]-history[0])/(len(history)-1) if len(history)>1 else 0.0
                predictions={"recent_mean":mean,"last_value":last,"trend":last+slope}
                for model,prediction in predictions.items():
                    errors[model].append(abs(y[target_idx]-prediction))
            scores={model:sum(values)/len(values) for model,values in errors.items() if values}
            if not scores:
                result[name]={"model":"last_value","mae":None,"samples":len(y),"ready":False}
                continue
            best=min(scores,key=scores.get)
            if best!="last_value" and scores[best]>=scores.get("last_value",float("inf"))*0.95:
                best="last_value"
            result[name]={"model":best,"mae":round(scores[best],8),
                          "scores":{k:round(v,8) for k,v in scores.items()},
                          "samples":len(y),"ready":len(y)>=24}
        return result

    def _ensemble_confidence(c, series_key, horizon_hours=1):
        import math
        import statistics
        rows=_eligible_market_rows(c,10000,include_ts=True,require_site_tariff=False)
        idx={"btc":1,"gpu":2,"energy":3}[series_key]
        valid=[r for r in rows if r[idx] is not None]
        y=[float(r[idx]) for r in valid]
        if len(y)<216:
            return 0.55
        timestamps=[float(r[0]) for r in valid]
        gaps=[timestamps[i]-timestamps[i-1] for i in range(1,len(timestamps))
              if timestamps[i]>timestamps[i-1]]
        interval_seconds=statistics.median(gaps) if gaps else 300.0
        if interval_seconds<=0:
            return 0.55
        sample_steps=max(1,round((float(horizon_hours)*3600.0)/interval_seconds))
        weekly_steps=max(1,round(168.0*3600.0/interval_seconds))
        confidence_stride=max(1,math.ceil(sample_steps/8))
        first_origin=len(y)-sample_steps-24*confidence_stride
        if first_origin<weekly_steps+24:
            return 0.55
        log_scale=series_key=="btc"
        price_values=[r[4] for r in valid] if series_key=="btc" else None
        network_values=None
        if series_key=="btc":
            hashrate=[r[5] for r in valid]
            difficulty=[r[6] for r in valid]
            if all(v is not None and float(v)>0 for v in hashrate):
                network_values=hashrate
            elif all(v is not None and float(v)>0 for v in difficulty):
                network_values=difficulty
        model_errors=[]
        baseline_errors=[]
        for origin in range(first_origin,len(y)-sample_steps,confidence_stride):
            training=y[:origin+1]
            prices=price_values[:origin+1] if price_values is not None else None
            networks=network_values[:origin+1] if network_values is not None else None
            weights=_adaptive_horizon_weights(training,sample_steps,interval_seconds,log_scale=log_scale,
                btc_price_values=prices,network_values=networks)
            model_values=[math.log(max(v,1e-12)) for v in training] if log_scale else training
            candidates=_horizon_candidate_values(model_values,len(training)-1,sample_steps,interval_seconds)
            if log_scale:
                candidates={name:math.exp(max(-50.0,min(50.0,value))) for name,value in candidates.items()}
            if prices is not None and networks is not None:
                structural=_btc_price_network_candidate(training,prices,networks,
                    len(training)-1,sample_steps,interval_seconds,network_damping=0.25)
                network_hold=_btc_price_network_candidate(training,prices,networks,
                    len(training)-1,sample_steps,interval_seconds,network_damping=0.0)
                if structural is not None:
                    candidates["btc_price_network_structural"]=structural
                if network_hold is not None:
                    candidates["btc_price_trend_network_hold"]=network_hold
            predicted=sum(weights[name]*candidates.get(name,training[-1]) for name in weights)
            actual=y[origin+sample_steps]
            model_errors.append(abs(actual-predicted))
            baseline_errors.append(abs(actual-y[origin]))
        if len(model_errors)<24:
            return 0.55
        baseline_mae=statistics.fmean(baseline_errors)
        if baseline_mae<=1e-12:
            return 0.55
        skill=1.0-statistics.fmean(model_errors)/baseline_mae
        confidence=0.55+0.40*max(0.0,min(1.0,skill))
        return round(max(0.55,min(0.95,confidence)),3)

    def _settled_learning_stats(c, farm_id, strategy):
        rows=c.execute("SELECT predicted_value,actual_value,actual_best_value,regret_eur_kwh FROM decision_ledger WHERE farm_id=? AND chosen=? AND status='settled' AND predicted_value IS NOT NULL AND actual_value IS NOT NULL ORDER BY ts DESC LIMIT 100",(farm_id,strategy)).fetchall()
        if not rows: return {"samples":0,"mae":None,"forecast_hit_rate":None,"winner_accuracy":None,"avg_regret_eur_kwh":None}
        pairs=[(float(r[0]),float(r[1])) for r in rows]
        mae=sum(abs(a-b) for a,b in pairs)/len(pairs)
        hits=sum(1 for a,b in pairs if abs(a-b)<=max(0.01,abs(a)*0.10))/len(pairs)
        winner=sum(1 for r in rows if r[2] is not None and abs(float(r[1])-float(r[2]))<1e-9)/len(rows)
        regrets=[float(r[3]) for r in rows if r[3] is not None]
        return {"samples":len(pairs),"mae":round(mae,8),"forecast_hit_rate":round(hits,3),
                "winner_accuracy":round(winner,3) if rows else None,
                "avg_regret_eur_kwh":round(sum(regrets)/len(regrets),8) if regrets else None}

    def _snapshot_is_market_ready(payload):
        # Global market readiness covers hashprice, GPU rental price, and FX only.
        # Country/site electricity tariffs are supplied separately and never inferred from Austria.
        import math
        if not isinstance(payload,dict):
            return False
        quality=payload.get("data_quality")
        fields=quality.get("fields") if isinstance(quality,dict) else None
        if not isinstance(fields,dict):
            return False
        required={
            "btc_hashprice_usd_ph_day": (0.0, float("inf"), 900.0),
            "gpu_l40s_usd_hour": (0.0, float("inf"), 900.0),
            "eur_usd": (0.0, float("inf"), 96.0*3600.0),
        }
        for key,(minimum,maximum,max_age) in required.items():
            field=fields.get(key)
            if not isinstance(field,dict) or field.get("source")!="external" or field.get("available") is not True:
                return False
            try:
                value=float(payload[key])
                age=float(field["age_seconds"])
                if not math.isfinite(value) or not math.isfinite(age):
                    return False
                if value<=minimum or value>maximum or age < -60 or age>max_age:
                    return False
            except (KeyError,TypeError,ValueError,OverflowError):
                return False
        return True

    def _snapshot_is_learning_eligible(payload):
        # Historical model-fitting/backtest targets must be independently sourced, numerically valid, and fresh.
        # Site-specific tariffs are required; another country's spot price is never substituted.
        # Do not let hand-edited/corrupt payload metadata mark stale or nonsensical values eligible.
        import math
        if not isinstance(payload,dict):
            return False
        quality=payload.get("data_quality")
        fields=quality.get("fields") if isinstance(quality,dict) else None
        if not isinstance(fields,dict):
            return False
        required={
            "btc_hashprice_usd_ph_day": (0.0, float("inf"), 900.0),
            "gpu_l40s_usd_hour": (0.0, float("inf"), 900.0),
            "eur_usd": (0.0, float("inf"), 96.0*3600.0),
            "site_energy_cost_eur_kwh": (-1.0, 10.0, 7200.0),
        }
        for key,(minimum,maximum,max_age) in required.items():
            field=fields.get(key)
            if not isinstance(field,dict) or field.get("source")!="external" or field.get("available") is not True:
                return False
            try:
                value=float(payload[key])
                age=float(field["age_seconds"])
                if not math.isfinite(value) or not math.isfinite(age):
                    return False
                if value<=minimum or value>maximum or age<0 or age>max_age:
                    return False
            except (KeyError,TypeError,ValueError,OverflowError):
                return False
        return True

    def _online_learning_update(c, farm_id):
        from datetime import datetime
        import math
        _ensure_market_table(c)
        _ensure_learning_tables(c)
        # Market outcomes must be later, fully external global observations. For site energy,
        # prefer a verified tariff from that observation; otherwise use the tariff captured
        # with the decision. Never substitute an unrelated regional price.
        snaps=c.execute("SELECT ts,payload FROM market_snapshots ORDER BY ts ASC").fetchall()
        decisions=c.execute("SELECT id,chosen,predicted_value,ts,energy_cost_eur_kwh FROM decision_ledger WHERE farm_id=? AND status='open' ORDER BY ts ASC LIMIT 100",(farm_id,)).fetchall()
        settled=0
        skipped_invalid=0
        skipped_ineligible=0
        sources_used=set()
        tariff_basis_used={"verified_site_snapshot":0,"decision_input":0}
        for d in decisions:
            try:
                decision_ts=float(d[3])
                if not math.isfinite(decision_ts): continue
            except (TypeError,ValueError):
                try: decision_ts=datetime.fromisoformat(str(d[3]).replace("Z","+00:00")).timestamp()
                except Exception: continue
            for snap in snaps:
                try: snap_ts=float(snap[0])
                except (TypeError,ValueError): continue
                if not math.isfinite(snap_ts) or snap_ts<=decision_ts: continue
                try: payload=json.loads(snap[1])
                except Exception:
                    skipped_invalid+=1
                    continue
                if not _snapshot_is_market_ready(payload):
                    skipped_ineligible+=1
                    continue
                # Require compute-market inputs after provenance has been validated.
                required=("btc_hashprice_usd_ph_day","gpu_l40s_usd_hour")
                parsed={}
                valid=True
                for key in required:
                    try:
                        value=float(payload[key])
                        if not math.isfinite(value) or value<0: valid=False; break
                        parsed[key]=value
                    except (KeyError,TypeError,ValueError):
                        valid=False; break
                if not valid:
                    skipped_invalid+=1
                    continue
                def finite_or(key, default, minimum=0.000001):
                    try:
                        value=float(payload.get(key,default))
                        return value if math.isfinite(value) and value>=minimum else default
                    except (TypeError,ValueError):
                        return default
                site_energy=None
                site_energy_basis=None
                site_field=(payload.get("data_quality",{}).get("fields",{}).get("site_energy_cost_eur_kwh")
                    if isinstance(payload.get("data_quality"),dict) else None)
                try:
                    candidate=float(payload["site_energy_cost_eur_kwh"])
                    site_age=float(site_field["age_seconds"])
                    if (isinstance(site_field,dict) and site_field.get("source")=="external" and site_field.get("available") is True
                        and math.isfinite(candidate) and -1.0<=candidate<=10.0
                        and math.isfinite(site_age) and 0<=site_age<=7200):
                        site_energy=candidate
                        site_energy_basis="verified_site_snapshot"
                except (KeyError,TypeError,ValueError,OverflowError):
                    pass
                if site_energy is None:
                    try:
                        candidate=float(d[4])
                        if math.isfinite(candidate) and -1.0<=candidate<=10.0:
                            site_energy=candidate
                            site_energy_basis="decision_input"
                    except (TypeError,ValueError,OverflowError):
                        pass
                if site_energy is None:
                    skipped_invalid+=1
                    continue
                scenario=ScenarioIn(
                    btc_hashprice_usd_ph_day=parsed["btc_hashprice_usd_ph_day"],
                    gpu_hourly_usd=parsed["gpu_l40s_usd_hour"],
                    eur_usd=finite_or("eur_usd",1.1205),
                    energy_cost_eur_kwh=site_energy,
                    gpu_power_kw=finite_or("gpu_l40s_power_kw",0.35),
                    gpu_utilization=max(0.0,min(1.0,finite_or("gpu_utilization",0.70,0.0))),
                    gpu_platform_fee=max(0.0,min(1.0,finite_or("gpu_platform_fee",0.15,0.0)))
                )
                economics=_economics(scenario)
                actual=economics.get(d[1])
                if actual is None or not math.isfinite(float(actual)): 
                    skipped_invalid+=1
                    continue
                actual_best=max(economics.values())
                regret=max(0.0,actual_best-float(actual))
                sources_used.add(str(payload.get("source") or payload.get("data_quality",{}).get("overall") or "unspecified"))
                tariff_basis_used[site_energy_basis]+=1
                c.execute("UPDATE decision_ledger SET actual_value=?,actual_best_value=?,regret_eur_kwh=?,status='settled',settled_at=? WHERE id=? AND status='open'",
                          (float(actual),float(actual_best),float(regret),time.time(),d[0]))
                settled+=1
                break
        try: c.commit()
        except Exception: pass
        return {"settled_now":settled,"open_remaining":max(0,len(decisions)-settled),
                "skipped_invalid_snapshots":skipped_invalid,"skipped_ineligible_snapshots":skipped_ineligible,
                "snapshot_sources_used":sorted(sources_used),
                "site_energy_tariff_basis_used":tariff_basis_used,
                "method":"first_later_external_global_market_snapshot"}

    def _forecast_learning(c, farm_id):
        _ensure_learning_tables(c)
        rows=c.execute("SELECT status,predicted_value,actual_value,confidence FROM decision_ledger WHERE farm_id=? ORDER BY ts DESC LIMIT 500",(farm_id,)).fetchall()
        settled=[r for r in rows if r[0]=="settled" and r[2] is not None]
        mae=sum(abs(float(r[2])-float(r[1])) for r in settled)/len(settled) if settled else None
        open_count=sum(1 for r in rows if r[0]=="open")
        return {"samples":len(rows),"settled":len(settled),"open":open_count,
                "mae_eur_kwh":round(mae,6) if mae is not None else None,
                "learning_ready":len(settled)>=5,
                "status":"calibrating" if len(settled)<5 else "learning",
                "recommendation_only":True}

    @app.get("/api/v1/market/data-health")
    def market_data_health():
        c=init_db(); _ensure_market_table(c)
        rows=c.execute("SELECT ts,payload FROM market_snapshots ORDER BY ts DESC LIMIT ?",(500,)).fetchall()
        now=time.time()
        eligible=[]; market_ready=[]; excluded=0; missing_site_tariff=0
        latest_quality=None; latest_source=None
        latest_snapshot_ts=float(rows[0][0]) if rows else None
        latest_snapshot_age=max(0.0,now-latest_snapshot_ts) if latest_snapshot_ts is not None else None
        latest_snapshot_payload={}
        if rows:
            try:
                parsed_latest=json.loads(rows[0][1] or "{}")
                if isinstance(parsed_latest,dict):
                    latest_snapshot_payload=parsed_latest
            except (TypeError,ValueError,json.JSONDecodeError):
                latest_snapshot_payload={}
        for row in rows:
            try:
                payload=json.loads(row[1] or "{}")
                if not isinstance(payload,dict):
                    excluded+=1
                    continue
                if latest_quality is None:
                    latest_quality=payload.get("data_quality")
                    latest_source=payload.get("source","unknown")
                globally_ready=_snapshot_is_market_ready(payload)
                site_eligible=_snapshot_is_learning_eligible(payload)
                if globally_ready:
                    market_ready.append({"ts":float(row[0]),"payload":payload})
                if site_eligible:
                    eligible.append({"ts":float(row[0]),"payload":payload})
                else:
                    excluded+=1
                    # Distinguish a missing site tariff from genuinely unusable global data.
                    if globally_ready:
                        fields=(payload.get("data_quality",{}).get("fields",{})
                            if isinstance(payload.get("data_quality"),dict) else {})
                        field=fields.get("site_energy_cost_eur_kwh") if isinstance(fields,dict) else None
                        try:
                            tariff=float(payload["site_energy_cost_eur_kwh"])
                            age=float(field["age_seconds"])
                            valid=(isinstance(field,dict) and field.get("source")=="external"
                                and field.get("available") is True and __import__("math").isfinite(tariff)
                                and -1.0<=tariff<=10.0 and __import__("math").isfinite(age) and 0<=age<=7200)
                        except (KeyError,TypeError,ValueError,OverflowError):
                            valid=False
                        if not valid:
                            missing_site_tariff+=1
            except (TypeError,ValueError,json.JSONDecodeError):
                excluded+=1
        newest=eligible[0] if eligible else None
        age=max(0.0,now-newest["ts"]) if newest else None
        newest_market=market_ready[0] if market_ready else None
        market_age=max(0.0,now-newest_market["ts"]) if newest_market else None
        status="missing" if not rows else ("no_eligible_data" if not newest else ("stale" if age>900 else "eligible_data_available"))
        warnings=[]
        if not rows:
            warnings.append("No market snapshots have been stored.")
        if not newest:
            if market_ready:
                warnings.append(
                    f"No historical snapshot has a verified site-specific tariff. {len(market_ready)} globally eligible market snapshots can still be backtested with an explicit constant tariff; no tariff is inferred or assumed automatically."
                )
            else:
                warnings.append("No snapshot has verified external provenance for all required market fields.")
        elif age>900:
            warnings.append("The latest eligible external snapshot with a site tariff is older than 15 minutes.")
        if excluded:
            warnings.append("Reference, mixed, incomplete, and unknown-provenance snapshots are excluded from site-tariff learning. International walk-forward backtests may use an explicitly supplied constant tariff.")
        collection_status=("never_collected" if latest_snapshot_ts is None else
            "recent_snapshot" if latest_snapshot_age is not None and latest_snapshot_age<=1200 else "stale_snapshot")
        latest_quality_fields=(latest_snapshot_payload.get("data_quality",{}).get("fields",{})
            if isinstance(latest_snapshot_payload.get("data_quality",{}),dict) else {})
        return {
            "status":status,
            "snapshots_scanned":len(rows),
            "eligible_snapshots":len(eligible),
            "site_tariff_eligible_snapshots":len(eligible),
            "market_ready_snapshots":len(market_ready),
            "snapshots_missing_site_tariff":missing_site_tariff,
            "excluded_or_invalid_snapshots":excluded,
            "latest_snapshot_source":latest_source,
            "latest_snapshot_quality":latest_quality,
            "latest_snapshot_timestamp":latest_snapshot_ts,
            "latest_snapshot_age_seconds":round(latest_snapshot_age,1) if latest_snapshot_age is not None else None,
            "collection_status":collection_status,
            "latest_snapshot_providers":latest_snapshot_payload.get("providers",[]),
            "latest_snapshot_fields":latest_quality_fields,
            "latest_eligible_timestamp":newest["ts"] if newest else None,
            "latest_eligible_age_seconds":round(age,1) if age is not None else None,
            "latest_market_ready_timestamp":newest_market["ts"] if newest_market else None,
            "latest_market_ready_age_seconds":round(market_age,1) if market_age is not None else None,
            "learning_fields_required":["btc_hashprice_usd_ph_day","gpu_l40s_usd_hour","eur_usd","site_energy_cost_eur_kwh"],
            "backtest_capabilities":{
                "explicit_constant_tariff_supported":True,
                "tariff_range_eur_kwh":{"minimum":-1.0,"maximum":10.0},
                "mode":"user_supplied_constant",
                "site_tariff_required_for_unassumed_learning":True
            },
            "warnings":warnings,
            "recommendation_only":True,
            "hardware_write":False
        }

    @app.get("/api/v1/farms/{farm_id}/paper-trading")
    def paper_trading_status(farm_id:str,authorization:str|None=Header(default=None)):
        uid=user(authorization); c=init_db()
        if not c.execute("SELECT 1 FROM synpora_saas_farms WHERE id=? AND user_id=?",(farm_id,uid)).fetchone():
            raise HTTPException(404,"Farm not found")
        _ensure_learning_tables(c)
        rows=c.execute("SELECT chosen,predicted_value,confidence,status,actual_value,actual_best_value,regret_eur_kwh,ts,settled_at,id FROM decision_ledger WHERE farm_id=? ORDER BY ts DESC LIMIT 500",(farm_id,)).fetchall()
        settled=[r for r in rows if r[3]=="settled" and r[4] is not None]
        open_rows=[r for r in rows if r[3]=="open"]
        now=time.time(); by_strategy={}
        for strategy in ("AI Compute","BTC Mining","Battery","Grid"):
            group=[r for r in settled if r[0]==strategy]
            by_strategy[strategy]={"settled":len(group),
                "mean_prediction_error_eur_kwh":round(sum(abs(float(r[4])-float(r[1])) for r in group)/len(group),6) if group else None,
                "mean_regret_eur_kwh":round(sum(float(r[6] or 0.0) for r in group)/len(group),6) if group else None}
        errors=[abs(float(r[4])-float(r[1])) for r in settled]
        regrets=[float(r[6] or 0.0) for r in settled]
        return {"farm_id":farm_id,"mode":"paper_trading_only",
            "status":"collecting" if len(settled)<24 else "evaluation_available",
            "decisions_tracked":len(rows),"settled_decisions":len(settled),"open_decisions":len(open_rows),
            "oldest_open_age_seconds":round(max(0.0,now-min(float(r[7]) for r in open_rows)),1) if open_rows else None,
            "mean_prediction_error_eur_kwh":round(sum(errors)/len(errors),6) if errors else None,
            "mean_regret_eur_kwh":round(sum(regrets)/len(regrets),6) if regrets else None,
            "strategy_metrics":by_strategy,
            "recent_decisions":[{"strategy":r[0],"predicted_value_eur_kwh":float(r[1]),"confidence":float(r[2]),
                "status":r[3],"actual_value_eur_kwh":float(r[4]) if r[4] is not None else None,
                "actual_best_value_eur_kwh":float(r[5]) if r[5] is not None else None,
                "regret_eur_kwh":float(r[6]) if r[6] is not None else None,"timestamp":float(r[7]),
                "settled_at":float(r[8]) if r[8] is not None else None,"decision_id":str(r[9])} for r in rows[:50]],
            "recommendation_only":True,"hardware_write":False,
            "warnings":["This endpoint reports recommendations only; it does not execute trades or control hardware.",
                *(["Fewer than 24 settled decisions are available; performance conclusions are premature."] if len(settled)<24 else [])]}

    @app.get("/api/v1/system/release")
    def release_status():
        return {"product":"SYNPORA","release":"1.3.3","build_commit":os.getenv("RAILWAY_GIT_COMMIT_SHA",os.getenv("SOURCE_VERSION","unknown")),"ai_core":"risk_aware_walk_forward_v3_economic_costs",
                "mode":"recommendation_only","hardware_write":False,"autonomous_control":False,
                "features":["market_intelligence","adaptive_forecast","model_selection","decision_ledger","self_learning","calibrated_confidence","provenance_gated_walk_forward_backtest","paper_trading_observability","tail_risk_metrics","deterministic_stress_tests","secure_allowlisted_market_feed","operations_dashboard","equipment_depreciation_uptime_maintenance_tax","email_verification","password_recovery","shared_database_login_rate_limit","password_reset_session_revocation","public_gpu_market_data","timestamped_hashprice_fallback","site_specific_energy_price_learning","constant_tariff_walk_forward_backtest"],
                "status":"production_candidate"}

    @app.get("/api/v1/system/production-readiness")
    def production_readiness():
        import math, re
        db_configured=bool(os.getenv("DATABASE_URL") or os.getenv("POSTGRES_URL"))
        jwt_configured=bool(os.getenv("SYNPORA_JWT_SECRET","").strip())
        jwt_secret_strong=len(os.getenv("SYNPORA_JWT_SECRET","").strip())>=32
        market_token_configured=bool(os.getenv("SYNPORA_MARKET_ADMIN_TOKEN","").strip())
        market_token_strong=len(os.getenv("SYNPORA_MARKET_ADMIN_TOKEN","").strip())>=32
        db_reachable=False
        db_schema_ready=False
        db_backend="unavailable" if _database_required() else "sqlite_fallback"
        db_error=None
        market_data_ready=False
        market_data_latest_ready_age_seconds=None
        market_data_ready_snapshots=0
        market_data_latest_eligible_age_seconds=None
        market_data_eligible_snapshots=0
        market_data_field_diagnostics={}
        market_data_latest_snapshot_age_seconds=None
        c=None
        try:
            c=init_db()
            c.execute("SELECT 1").fetchone()
            db_reachable=bool(DB_URL and c.is_postgres)
            db_backend="postgresql" if db_reachable else "sqlite_fallback"
            required_database_tables=["market_snapshots","synpora_saas_users","synpora_saas_farms","synpora_saas_assets","synpora_auth_tokens","synpora_auth_rate_limits"]
            for table in required_database_tables:
                # Names are static constants, never caller input.
                c.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone()
            db_schema_ready=True
            # Global market readiness requires recent provenance-verified hashprice, GPU, and FX.
            # Learning/backtesting remains separately gated by complete site-relevant energy labels.
            market_rows=c.execute("SELECT ts,payload FROM market_snapshots ORDER BY ts DESC LIMIT 100").fetchall()
            now=time.time()
            for market_row in market_rows:
                try:
                    snap_ts=float(market_row["ts"] if hasattr(market_row,"keys") else market_row[0])
                    payload=json.loads(market_row["payload"] if hasattr(market_row,"keys") else market_row[1])
                    if isinstance(payload,dict):
                        snap_age=max(0.0,now-snap_ts)
                        if market_data_latest_snapshot_age_seconds is None:
                            market_data_latest_snapshot_age_seconds=round(snap_age,1)
                            quality=payload.get("data_quality",{})
                            fields=quality.get("fields",{}) if isinstance(quality,dict) else {}
                            required_market_fields=("btc_hashprice_usd_ph_day","gpu_l40s_usd_hour","eur_usd")
                            for field_name in required_market_fields:
                                field=fields.get(field_name,{}) if isinstance(fields,dict) else {}
                                if not isinstance(field,dict):
                                    field={}
                                age=field.get("age_seconds")
                                source=field.get("source","missing")
                                if source not in ("external","reference","missing"):
                                    source="missing"
                                provider=re.sub(r"[^A-Za-z0-9 _.-]","",str(field.get("provider","unknown")))[:80] or "unknown"
                                try:
                                    age_value=float(age)
                                    safe_age=round(age_value,1) if math.isfinite(age_value) and age_value>=0 else None
                                except (TypeError,ValueError,OverflowError):
                                    safe_age=None
                                market_data_field_diagnostics[field_name]={
                                    "available":bool(field.get("available",False)),
                                    "source":source,
                                    "provider":provider,
                                    "age_seconds":safe_age,
                                }
                        if _snapshot_is_market_ready(payload):
                            market_data_ready_snapshots+=1
                            if market_data_latest_ready_age_seconds is None:
                                market_data_latest_ready_age_seconds=snap_age
                        if _snapshot_is_learning_eligible(payload):
                            market_data_eligible_snapshots+=1
                            if market_data_latest_eligible_age_seconds is None:
                                market_data_latest_eligible_age_seconds=snap_age
                except Exception:
                    continue
            market_data_ready=bool(market_data_ready_snapshots>0 and market_data_latest_ready_age_seconds is not None and market_data_latest_ready_age_seconds<=900)
        except Exception as e:
            db_error=type(e).__name__
            if _database_required() and not db_reachable:
                db_backend="unavailable"
        finally:
            if c is not None:
                try: c.close()
                except Exception: pass
        email_settings=_email_provider_settings()
        smtp_host=email_settings["smtp_host"]; smtp_username=email_settings["smtp_username"]
        smtp_password=email_settings["smtp_password"]; smtp_from=email_settings["sender"]
        public_url=email_settings["public_url"]; smtp_configured=email_settings["smtp_configured"]
        email_delivery_configured=email_settings["configured"]; email_provider=email_settings["provider"]
        email_verification_required=os.getenv("SYNPORA_REQUIRE_EMAIL_VERIFICATION","1" if _database_required() else "0").strip().lower() in ("1","true","yes")
        ready=bool(db_configured and db_reachable and db_schema_ready and jwt_configured and jwt_secret_strong and market_token_configured and market_token_strong and email_delivery_configured and market_data_ready)
        market_data_guidance=[]
        if not market_data_ready:
            gpu_diag=market_data_field_diagnostics.get("gpu_l40s_usd_hour",{})
            if not gpu_diag.get("available") or gpu_diag.get("source")!="external":
                if not os.getenv("SYNPORA_VAST_API_KEY","").strip() and not os.getenv("SYNPORA_MARKET_DATA_URL","").strip():
                    market_data_guidance.append("Configure SYNPORA_VAST_API_KEY in Railway Variables or provide an HTTPS market feed whose host is listed in SYNPORA_MARKET_DATA_ALLOWED_HOSTS.")
                else:
                    market_data_guidance.append("Verify the configured GPU provider returns timestamped L40S on-demand prices no older than 900 seconds.")
            missing=[name for name in ("btc_hashprice_usd_ph_day","gpu_l40s_usd_hour","eur_usd")
                     if market_data_field_diagnostics.get(name,{}).get("source")!="external"]
            if missing:
                market_data_guidance.append("Missing or non-external required market fields: "+", ".join(missing)+". Reference values do not satisfy production readiness.")
            market_data_guidance.append("Do not lower freshness limits; global readiness requires external hashprice, GPU, and FX observations with source-appropriate freshness.")
        if market_data_ready and market_data_eligible_snapshots==0:
            market_data_guidance.append("Global market feeds are live. Historical model fitting and snapshot-priced benchmarks require verified site-specific energy-price observations; walk-forward backtests can use an explicit constant tariff, while online learning can use each decision's captured tariff.")
        return {"database_configured":db_configured,"database_reachable":db_reachable,
                "database_schema_ready":db_schema_ready,"required_database_tables":required_database_tables if "required_database_tables" in locals() else ["market_snapshots","synpora_saas_users","synpora_saas_farms","synpora_saas_assets","synpora_auth_tokens","synpora_auth_rate_limits"],"database_backend":db_backend,"database_error":db_error,
                "market_data_ready":market_data_ready,"market_data_ready_snapshots_scanned":market_data_ready_snapshots,
                "market_data_latest_ready_age_seconds":round(market_data_latest_ready_age_seconds,1) if market_data_latest_ready_age_seconds is not None else None,
                "market_data_eligible_snapshots_scanned":market_data_eligible_snapshots,
                "market_data_latest_eligible_age_seconds":round(market_data_latest_eligible_age_seconds,1) if market_data_latest_eligible_age_seconds is not None else None,
                "market_data_latest_snapshot_age_seconds":market_data_latest_snapshot_age_seconds,
                "market_data_field_diagnostics":market_data_field_diagnostics,
                "market_data_guidance":market_data_guidance,
                "jwt_secret_configured":jwt_configured,"jwt_secret_strong":jwt_secret_strong,
                "smtp_configured":smtp_configured,"smtp_host_configured":bool(smtp_host),
                "smtp_auth_configured":bool(smtp_username and smtp_password),"smtp_from_configured":bool(smtp_from),
                "email_provider":email_provider,"email_delivery_configured":email_delivery_configured,
                "resend_api_key_configured":bool(email_settings["resend_key"]),
                "public_url_https":public_url.startswith("https://"),"email_verification_required":email_verification_required,
                "market_admin_token_configured":market_token_configured,"market_admin_token_strong":market_token_strong,
                "market_data_feed_configured":bool(os.getenv("SYNPORA_MARKET_DATA_URL","").strip()),
                "market_data_feed_https":bool(urlparse(os.getenv("SYNPORA_MARKET_DATA_URL","").strip()).scheme=="https" and urlparse(os.getenv("SYNPORA_MARKET_DATA_URL","").strip()).hostname) if os.getenv("SYNPORA_MARKET_DATA_URL","").strip() else False,
                "market_data_feed_host_allowlisted":_market_feed_host_allowed(os.getenv("SYNPORA_MARKET_DATA_URL","").strip()) if os.getenv("SYNPORA_MARKET_DATA_URL","").strip() else False,
                "market_data_feed_api_key_configured":bool(os.getenv("SYNPORA_MARKET_DATA_API_KEY","").strip()),
                "market_data_allowed_hosts_configured":bool(os.getenv("SYNPORA_MARKET_DATA_ALLOWED_HOSTS","").strip()),
                "vast_api_key_configured":bool(os.getenv("SYNPORA_VAST_API_KEY","").strip()),
                "builtin_market_sources_enabled":os.getenv("SYNPORA_DISABLE_BUILTIN_MARKET_SOURCES","").strip().lower() not in ("1","true","yes"),
                "market_data_mode":"configured_feed_plus_builtin_sources" if os.getenv("SYNPORA_MARKET_DATA_URL","").strip() else "builtin_sources_with_reference_fallback",
                "hardware_write_enabled":False,"autonomous_control_enabled":False,
                "recommendation_only":True,"external_market_layer":True,
                "status":"ready" if ready else "configuration_required"}


    @app.post("/api/v1/system/email-connection-test")
    def email_connection_test(x_market_token:str|None=Header(default=None,alias="X-SYNPORA-MARKET-TOKEN")):
        # Admin-only diagnostic. Resend send-only API keys cannot query /domains,
        # so verify them with one explicitly configured, harmless test message.
        require_market_admin(x_market_token)
        try:
            settings=_email_provider_settings()
            if not settings["configured"]: raise RuntimeError("Email provider is not configured")
            if settings["provider"]=="resend":
                recipient=os.getenv("SYNPORA_EMAIL_TEST_RECIPIENT","").strip()
                if not recipient:
                    raise RuntimeError("Test recipient is not configured")
                _send_security_email(recipient,"SYNPORA – E-Mail-Verbindungstest",
                    "Dies ist eine einmalige technische Testnachricht von SYNPORA. "
                    "Sie prueft API-Schluessel und E-Mail-Zustellung ueber Resend. "
                    "Es ist keine Aktion erforderlich.")
                return {"email_delivery":"accepted","email_provider":"resend",
                        "api_authenticated":True,"test_recipient_configured":True}
            import smtplib, ssl
            host=settings["smtp_host"]; port=settings["smtp_port"]
            if port==465:
                with smtplib.SMTP_SSL(host,port,timeout=8,context=ssl.create_default_context()) as smtp:
                    smtp.login(settings["smtp_username"],settings["smtp_password"]); code,_=smtp.noop()
            else:
                with smtplib.SMTP(host,port,timeout=8) as smtp:
                    smtp.ehlo(); smtp.starttls(context=ssl.create_default_context()); smtp.ehlo()
                    smtp.login(settings["smtp_username"],settings["smtp_password"]); code,_=smtp.noop()
            if int(code)<200 or int(code)>=400: raise RuntimeError("SMTP health check rejected")
            return {"email_delivery":"connected","email_provider":"smtp","smtp_authenticated":True,"tls_required":True}
        except Exception as exc:
            raise HTTPException(503,detail={"email_delivery":"unavailable","error_class":type(exc).__name__})

    @app.post("/api/v1/system/email-delivery-test")
    def email_delivery_test(x_market_token:str|None=Header(default=None,alias="X-SYNPORA-MARKET-TOKEN")):
        # Sends exactly one harmless test message to a preconfigured, controlled mailbox.
        require_market_admin(x_market_token)
        recipient=os.getenv("SYNPORA_EMAIL_TEST_RECIPIENT","").strip()
        if not recipient:
            raise HTTPException(503,{"email_delivery":"unavailable","error":"test_recipient_not_configured"})
        try:
            settings=_email_provider_settings()
            if not settings["configured"]:
                raise RuntimeError("Email provider is not configured")
            _send_security_email(recipient,"SYNPORA – E-Mail-Zustellungstest",
                "Dies ist eine einmalige technische Testnachricht von SYNPORA. "
                "Sie prueft den tatsaechlichen Versand ueber den konfigurierten E-Mail-Dienst. "
                "Es ist keine Aktion erforderlich.")
            return {"email_delivery":"accepted","email_provider":settings["provider"],
                    "test_recipient_configured":True}
        except Exception as exc:
            raise HTTPException(503,{"email_delivery":"unavailable","error_class":type(exc).__name__})

    @app.get("/api/v1/farms/{farm_id}/ai-status")
    def ai_status(farm_id:str,authorization:str|None=Header(default=None)):
        uid=user(authorization); c=init_db()
        if not c.execute("SELECT 1 FROM synpora_saas_farms WHERE id=? AND user_id=?",(farm_id,uid)).fetchone(): raise HTTPException(404,"Farm not found")
        stats={s:_settled_learning_stats(c,farm_id,s) for s in ("AI Compute","BTC Mining","Battery","Grid")}
        total=sum(v["samples"] for v in stats.values())
        readiness="cold_start" if total<8 else ("learning" if total<24 else "calibrated")
        return {"farm_id":farm_id,"status":readiness,"total_settled_samples":total,"strategies":stats,
                "self_learning":True,"recommendation_only":True,"hardware_write":False}

    @app.get("/api/v1/farms/{farm_id}/forecast-health")
    def forecast_health(farm_id:str,authorization:str|None=Header(default=None)):
        uid=user(authorization); c=init_db()
        if not c.execute("SELECT 1 FROM synpora_saas_farms WHERE id=? AND user_id=?",(farm_id,uid)).fetchone(): raise HTTPException(404,"Farm not found")
        return {"farm_id":farm_id,"btc":_settled_learning_stats(c,farm_id,"BTC Mining"),"gpu":_settled_learning_stats(c,farm_id,"AI Compute"),"mode":"self_calibrating","recommendation_only":True}
    
    @app.post("/api/v1/farms/{farm_id}/learning/update")
    def learning_update(farm_id:str,authorization:str|None=Header(default=None)):
        uid=user(authorization); c=init_db()
        if not c.execute("SELECT 1 FROM synpora_saas_farms WHERE id=? AND user_id=?",(farm_id,uid)).fetchone(): raise HTTPException(404,"Farm not found")
        settlement=_online_learning_update(c,farm_id)
        stats={}
        for strategy in ("AI Compute","BTC Mining","Battery","Grid"):
            stats[strategy]=_settled_learning_stats(c,farm_id,strategy)
        return {"farm_id":farm_id,**settlement,"calibration":stats,"mode":"self_learning","recommendation_only":True,"hardware_write":False}

    @app.post("/api/v1/farms/{farm_id}/forecast-plan")
    def forecast_plan(farm_id:str,x:DispatchIn,authorization:str|None=Header(default=None)):
        _validate_numeric_inputs(x)
        uid=user(authorization); c=init_db()
        _ensure_market_table(c)
        if not c.execute("SELECT 1 FROM synpora_saas_farms WHERE id=? AND user_id=?",(farm_id,uid)).fetchone(): raise HTTPException(404,"Farm not found")
        learn=_forecast_learning(c,farm_id)
        models=_model_select(c)
        models["energy"]={"model":"user_supplied_constant","mae":None,"samples":0,"ready":True,"forecasted":False}
        # Energy tariffs are site-specific user inputs; never infer them from another
        # location's spot market. Market forecasts require fresh, provenance-verified data.
        hours=max(1,min(72,x.horizon_hours))
        snapshot_freshness=_market_snapshot_freshness(c)
        try:
            adaptive_ready=(snapshot_freshness.get("status")=="fresh" and len(_eligible_market_rows(c,24,require_site_tariff=False))>=24)
        except Exception:
            adaptive_ready=False
        if adaptive_ready:
            btc_fc,btc_w=_ensemble_forecast(c,"btc",hours,x.btc_hashprice_usd_ph_day)
            gpu_fc,gpu_w=_ensemble_forecast(c,"gpu",hours,x.gpu_hourly_usd)
            for name,meta in (("btc",btc_w),("gpu",gpu_w)):
                ready_by_horizon=meta.get("training_ready_by_horizon",{})
                models[name]={"model":"horizon_specific_adaptive","mae":None,
                              "samples":meta.get("history_observations",0),
                              "ready":bool(ready_by_horizon) and all(ready_by_horizon.values()),
                              "ready_by_horizon":ready_by_horizon}
            conf={"btc":_ensemble_confidence(c,"btc",hours),"gpu":_ensemble_confidence(c,"gpu",hours),"energy":1.0}
            forecast_method="historical_adaptive_model_selection"
            forecast_source="fresh_external_market_data"
            market_warnings=[]
        else:
            btc_fc=[float(x.btc_hashprice_usd_ph_day)]*hours
            gpu_fc=[float(x.gpu_hourly_usd)]*hours
            btc_w={"method":"unverified_user_input_fallback","weights":{}}
            gpu_w={"method":"unverified_user_input_fallback","weights":{}}
            models["btc"]={"model":"unverified_user_input_fallback","samples":0,"ready":False}
            models["gpu"]={"model":"unverified_user_input_fallback","samples":0,"ready":False}
            conf={"btc":0.0,"gpu":0.0,"energy":0.0}
            forecast_method="user_input_fallback_unverified"
            forecast_source="unverified_user_input"
            market_warnings=["No fresh provenance-verified market snapshot; supplied BTC/GPU values are unverified fallbacks."]
        # Energy tariffs are site-specific user inputs and are held constant.
        energy_fc=[float(x.energy_cost_eur_kwh)]*hours
        energy_w={"method":"user_supplied_site_tariff","weights":{}}
        rows=[]
        for h in range(hours):
            # pv_kwh is a horizon total, not an hourly production forecast.
            # Allocate it evenly and label the assumption; never fabricate a solar curve.
            btc=btc_fc[h]; gpu=gpu_fc[h]; energy=energy_fc[h]
            pv=max(0.0,float(x.pv_kwh))/hours
            gpu_v=(gpu/x.eur_usd)*x.gpu_utilization*(1-x.gpu_platform_fee)/0.35
            btc_v=(btc/x.eur_usd)/(x.asic_efficiency_j_th*24)*0.98*0.98
            rows.append({"hour":h,"pv_kwh":round(pv,3),"gpu_hourly_usd":round(gpu,4),
                         "btc_hashprice_usd_ph_day":round(btc,4),"gpu_value_eur_kwh":round(gpu_v,5),"forecast_energy_cost_eur_kwh":round(energy,5),
                         "btc_value_eur_kwh":round(btc_v,5),"best_option":"AI Compute" if gpu_v>=btc_v else "BTC Mining"})
        forecast_quality=_forecast_quality(rows,models,conf,hours)
        forecast_quality["confidence_method"]="horizon_specific_rolling_origin_holdout_vs_persistence"
        forecast_quality["confidence_is_probability"]=False
        forecast_quality["warnings"].append("Energy cost is held at the supplied site tariff; no location-independent electricity-price forecast is applied.")
        forecast_quality["warnings"].append("Hourly PV is a flat allocation of the supplied horizon total; it is not a site-specific PV forecast.")
        forecast_quality["market_snapshot_freshness"]=snapshot_freshness
        forecast_quality["warnings"] += snapshot_freshness["warnings"] + market_warnings
        if not adaptive_ready or snapshot_freshness["status"] in ("missing","invalid","stale","reference_or_partial"):
            forecast_quality["status"]="degraded" if forecast_quality["valid"] else "invalid"
        return {"farm_id":farm_id,"horizon_hours":hours,"forecast":rows,
                "pv_profile_method":"flat_allocation_of_user_supplied_horizon_total",
                "method":forecast_method,"forecast_source":forecast_source,"learning":learn,"models":models,"ensemble_weights":{"btc":btc_w,"gpu":gpu_w,"energy":energy_w},"ensemble_confidence":conf,
                "forecast_quality":forecast_quality,
                "recommendation_only":True,"hardware_write":False}

    @app.post("/api/v1/farms/{farm_id}/dispatch-plan")
    def dispatch_plan(farm_id:str,x:DispatchIn,authorization:str|None=Header(default=None)):
        _validate_numeric_inputs(x)
        uid=user(authorization); c=init_db()
        _ensure_market_table(c)
        if not c.execute("SELECT 1 FROM synpora_saas_farms WHERE id=? AND user_id=?",(farm_id,uid)).fetchone(): raise HTTPException(404,"Farm not found")
        assets=[dict(r) for r in c.execute("SELECT id,name,kind,power_kw FROM synpora_saas_assets WHERE farm_id=? ORDER BY created_at",(farm_id,)).fetchall()]
        hours=max(1,min(72,x.horizon_hours)); dt=max(0.25,x.interval_hours)
        snapshot_freshness=_market_snapshot_freshness(c)
        latest_eligible=False
        try:
            latest_eligible=len(_eligible_market_rows(c,24,require_site_tariff=False))>=24
            if snapshot_freshness.get("status")!="fresh" or not latest_eligible:
                raise ValueError("No fresh provenance-verified market snapshot")
            btc_fc,btc_meta=_ensemble_forecast(c,"btc",hours,x.btc_hashprice_usd_ph_day)
            gpu_fc,gpu_meta=_ensemble_forecast(c,"gpu",hours,x.gpu_hourly_usd)
            forecast_training_ready_by_horizon={
                "btc":btc_meta.get("training_ready_by_horizon",{}),
                "gpu":gpu_meta.get("training_ready_by_horizon",{}),
            }
            forecast_training_ready=all(
                bool(v) and all(v.values()) for v in forecast_training_ready_by_horizon.values())
            forecast_source="adaptive_market_with_site_tariff_input"
            forecast_warnings=[]
        except Exception:
            btc_fc=[x.btc_hashprice_usd_ph_day]*hours
            gpu_fc=[x.gpu_hourly_usd]*hours
            forecast_training_ready_by_horizon={"btc":{},"gpu":{}}
            forecast_training_ready=False
            forecast_source="input_fallback_unverified"
            forecast_warnings=["Market forecast unavailable or not fresh/provenance-verified; supplied input values are used as unverified fallbacks."]
        # Never apply an Austrian or cross-user energy forecast to this farm.
        energy_fc=[float(x.energy_cost_eur_kwh)]*hours
        reserve=max(0,min(100,x.battery_reserve_pct)); cap=max(0,x.battery_capacity_kwh); soc=max(cap*reserve/100,min(cap,cap*x.battery_soc_pct/100))
        power=max(0,x.battery_power_kw); ce=max(.01,min(1,x.battery_charge_efficiency)); de=max(.01,min(1,x.battery_discharge_efficiency)); soc_min=cap*reserve/100; initial_soc=soc
        # The API accepts only a horizon PV total. A flat allocation is an explicit
        # neutral assumption, not a fabricated time-of-day solar forecast.
        pv_total=max(0.0,float(x.pv_kwh))
        pv=[pv_total/hours]*hours
        candidates=[{"name":a["name"],"kind":"AI Compute" if str(a["kind"]).upper()=="GPU" else "BTC Mining","power":float(a["power_kw"] or 0)} for a in assets if str(a["kind"]).upper() in ("GPU","BTC") and float(a["power_kw"] or 0)>0]
        plan=[]; trace=[]; summary={"btc_kwh":0.0,"gpu_kwh":0.0,"pv_generation_kwh":0.0,"pv_to_compute_kwh":0.0,"grid_export_kwh":0.0,"battery_charge_kwh":0.0,"battery_charge_stored_kwh":0.0,"battery_discharge_kwh":0.0,"battery_losses_kwh":0.0,"total_value_eur":0.0,"energy_cost_eur":0.0}
        for h in range(hours):
            eur_usd=max(0.01,float(x.eur_usd)); asic_eff=max(0.01,float(x.asic_efficiency_j_th)); gpu_util=max(0.0,min(1.0,float(x.gpu_utilization))); gpu_fee=max(0.0,min(0.99,float(x.gpu_platform_fee)))
            btc_gross=(float(btc_fc[h])/eur_usd)/(asic_eff*24)*.98*.98
            btc_over=max(0.0,x.btc_facility_overhead_kw)+max(0.0,x.facility_overhead_kw)
            btc_device_power=max(0.01,float(x.btc_device_power_kw))
            btc=(btc_gross*(btc_device_power/(btc_device_power+btc_over)) if btc_over else btc_gross)-float(energy_fc[h])
            gpu_gross=(float(gpu_fc[h])/eur_usd)*gpu_util*(1-gpu_fee)/(.35+max(0.0,x.gpu_facility_overhead_kw)+max(0.0,x.facility_overhead_kw))
            gpu=gpu_gross-float(energy_fc[h]); grid=max(0.0,x.grid_value_eur_kwh-max(0.0,x.grid_export_fee_eur_kwh)); price=float(energy_fc[h]); before=soc
            btc=max(0.0,btc); gpu=max(0.0,gpu)
            current_best=max(btc,gpu,grid)
            future=-float("inf")
            for j in range(h+1,hours):
                future_btc_gross=(float(btc_fc[j])/eur_usd)/(asic_eff*24)*.98*.98
                future_btc_over=max(0.0,x.btc_facility_overhead_kw)+max(0.0,x.facility_overhead_kw)
                future_btc_device=max(0.01,float(x.btc_device_power_kw))
                if future_btc_over:
                    future_btc_gross*=future_btc_device/(future_btc_device+future_btc_over)
                future_gpu_gross=(float(gpu_fc[j])/eur_usd)*gpu_util*(1-gpu_fee)/(.35+max(0.0,x.gpu_facility_overhead_kw)+max(0.0,x.facility_overhead_kw))
                future=max(future,max(0.0,future_btc_gross-float(energy_fc[j])),
                           max(0.0,future_gpu_gross-float(energy_fc[j])),grid)
            if future == -float("inf"):
                future=current_best
            round_trip=ce*de
            degradation=max(0.0,float(x.battery_degradation_eur_kwh))
            summary["pv_generation_kwh"]+=pv[h]
            # Charge only when the future net value, after round-trip losses and
            # degradation, exceeds the best current use/export value.
            charge=min(pv[h],power*dt,(cap-soc)/ce) if latest_eligible and future*round_trip-degradation>current_best+.005 and cap>soc else 0
            charge=max(0.0,charge); soc+=charge*ce; rem=pv[h]-charge
            summary["battery_charge_kwh"]+=charge
            summary["battery_charge_stored_kwh"]+=charge*ce
            summary["battery_losses_kwh"]+=charge*(1-ce)
            ranked=sorted(candidates,key=lambda a:gpu if a["kind"]=="AI Compute" else btc,reverse=True)
            for a in ranked:
                value=gpu if a["kind"]=="AI Compute" else btc; take=min(rem,a["power"]*dt)
                if take<=0: continue
                rem-=take; summary["pv_to_compute_kwh"]+=take; summary["total_value_eur"]+=value*take; summary["energy_cost_eur"]+=price*take; summary["gpu_kwh" if a["kind"]=="AI Compute" else "btc_kwh"]+=take
                plan.append({"hour":h,"asset":a["name"],"action":a["kind"],"pv_kwh":round(take,3),"battery_discharge_kwh":0,"battery_charge_kwh":round(charge,3),"grid_export_kwh":0,"value_eur_kwh":round(value,5),"soc_before_pct":round(100*before/cap,2) if cap else 0,"soc_after_pct":round(100*soc/cap,2) if cap else 0,"reason":"forecast-ranked opportunity"})
            if rem>0:
                summary["total_value_eur"]+=grid*rem; summary["grid_export_kwh"]+=rem
                plan.append({"hour":h,"asset":"Grid","action":"Grid","pv_kwh":round(rem,3),"battery_discharge_kwh":0,"battery_charge_kwh":round(charge,3),"grid_export_kwh":round(rem,3),"value_eur_kwh":round(grid,5),"soc_before_pct":round(100*before/cap,2) if cap else 0,"soc_after_pct":round(100*soc/cap,2) if cap else 0,"reason":"PV surplus"})
            # Discharge when today's best net compute margin beats the future
            # opportunity after round-trip losses and degradation. The previous
            # condition was reversed and discharged precisely when waiting was better.
            if latest_eligible and charge<=1e-9 and max(btc,gpu)>grid+.005 and current_best>future+degradation+.005 and soc>soc_min:
                kind="AI Compute" if gpu>=btc else "BTC Mining"; target=next((a for a in candidates if a["kind"]==kind),None); value=max(gpu,btc)
                if target:
                    take=min(target["power"]*dt,(soc-soc_min)*de,power*dt)
                    if take>0:
                        soc-=take/de; summary["battery_discharge_kwh"]+=take; summary["battery_losses_kwh"]+=take*(1/de-1); summary["total_value_eur"]+=value*take; summary["energy_cost_eur"]+=price*take; summary["gpu_kwh" if kind=="AI Compute" else "btc_kwh"]+=take
                        plan.append({"hour":h,"asset":target["name"],"action":kind,"pv_kwh":0,"battery_discharge_kwh":round(take,3),"battery_charge_kwh":0,"grid_export_kwh":0,"value_eur_kwh":round(value,5),"soc_before_pct":round(100*before/cap,2) if cap else 0,"soc_after_pct":round(100*soc/cap,2) if cap else 0,"reason":"future opportunity value"})
            trace.append({"hour":h,"soc_kwh":round(soc,3),"soc_pct":round(100*soc/cap,2) if cap else 0,"btc_value_eur_kwh":round(btc,5),"gpu_value_eur_kwh":round(gpu,5),"energy_cost_eur_kwh":round(price,5)})
        summary["pv_balance_error_kwh"]=round(summary["pv_generation_kwh"]-summary["pv_to_compute_kwh"]-summary["battery_charge_kwh"]-summary["grid_export_kwh"],6)
        summary["battery_soc_initial_kwh"]=round(initial_soc,3)
        summary["battery_soc_final_kwh"]=round(soc,3)
        summary["battery_soc_reserve_kwh"]=round(soc_min,3)
        summary["battery_soc_balance_error_kwh"]=round(soc-(initial_soc+summary["battery_charge_stored_kwh"]-summary["battery_discharge_kwh"]/de),6)
        summary["net_value_eur"]=round(summary["total_value_eur"],2)
        summary["battery_degradation_cost_eur"]=round(summary["battery_discharge_kwh"]*max(0.0,x.battery_degradation_eur_kwh),3)
        summary["net_value_eur"]=round(summary["net_value_eur"]-summary["battery_degradation_cost_eur"],2)
        dispatch_quality={"status":"unvalidated" if forecast_source=="adaptive_market_with_site_tariff_input" and forecast_training_ready else "degraded",
                          "empirical_forecast_release_gate":{"status":"blocked","reason":"No independently validated all-horizon release result is persisted for this production model revision."},
                          "market_data_status":"fresh_and_provenance_verified" if forecast_source=="adaptive_market_with_site_tariff_input" else "fallback_unverified",
                          "forecast_training_ready":forecast_training_ready,
                          "training_ready_by_horizon":forecast_training_ready_by_horizon,
                          "market_snapshot_freshness":snapshot_freshness,
                          "pv_profile_method":"flat_allocation_of_user_supplied_horizon_total",
                          "warnings":forecast_warnings+["Forecast freshness and provenance do not establish empirical forecast validation.","Hourly PV distribution is a flat allocation of the supplied horizon total; it is not a site-specific PV forecast."]}
        return {"farm_id":farm_id,"horizon_hours":hours,"interval_hours":dt,"plan":plan,"soc_trace":trace,"forecasts":{"btc_hashprice_usd_ph_day":btc_fc,"gpu_hourly_usd":gpu_fc,"energy_cost_eur_kwh":energy_fc},"summary":{k:round(v,3) if isinstance(v,float) else v for k,v in summary.items()},"constraints":{"battery_reserve_pct":reserve,"battery_capacity_kwh":cap,"battery_power_kw":power,"charge_efficiency":ce,"discharge_efficiency":de},"forecast_source":forecast_source,"forecast_quality":dispatch_quality,"optimizer":"forecast_aware_horizon_v2","objective":"maximize_expected_value_with_battery_opportunity_cost","recommendation_only":True,"hardware_write":False}

    @app.post("/api/v1/farms/{farm_id}/scenario")
    def scenario(farm_id:str,x:ScenarioIn,authorization:str|None=Header(default=None)):
        uid=user(authorization); c=init_db()
        if not c.execute("SELECT 1 FROM synpora_saas_farms WHERE id=? AND user_id=?",(farm_id,uid)).fetchone(): raise HTTPException(404,"Farm not found")
        values=_economics(x)
        assets=[dict(r) for r in c.execute("SELECT id,name,kind,power_kw FROM synpora_saas_assets WHERE farm_id=? ORDER BY created_at",(farm_id,)).fetchall()]
        asset_cost_models=[]
        for a in assets:
            kind=a["kind"].upper()
            if kind=="GPU" and a["power_kw"]>0:
                asset_x=x.model_copy(update={"gpu_power_kw":float(a["power_kw"])})
                asset_values=_economics(asset_x)
                values["AI Compute"]=asset_values["AI Compute"]
                asset_cost_models.append({"asset_id":a["id"],"name":a["name"],"kind":kind,
                    "power_kw":float(a["power_kw"]),"cost_model":_economic_cost_model(asset_x)})
            if kind=="BTC" and a["power_kw"]>0:
                asset_x=x.model_copy(update={"btc_device_power_kw":float(a["power_kw"])})
                asset_values=_economics(asset_x)
                values["BTC Mining"]=asset_values["BTC Mining"]
                asset_cost_models.append({"asset_id":a["id"],"name":a["name"],"kind":kind,
                    "power_kw":float(a["power_kw"]),"cost_model":_economic_cost_model(asset_x)})
        rows=[{"option":k,"value_eur_kwh":round(v,5),"net_eur":round(v*x.energy_kwh,2)} for k,v in values.items()]
        rows.sort(key=lambda r:r["value_eur_kwh"],reverse=True)
        best=rows[0]
        return {"farm_id":farm_id,"inputs":x.model_dump(),"ranking":rows,"best":best,
                "spread_eur_kwh":round(best["value_eur_kwh"]-rows[1]["value_eur_kwh"],5),
                "cost_model":_economic_cost_model(x),"asset_cost_models":asset_cost_models,
                "warnings":["Hardware capex, maintenance and tax default to zero unless supplied; review inputs before relying on rankings.",
                    *([ "Asset-specific power values were used for registered hardware." ] if asset_cost_models else [])],
                "recommendation_only":True,"hardware_write":False}

    @app.post("/api/v1/farms/{farm_id}/regret-analysis")
    def regret_analysis(farm_id:str,x:RegretAnalysisIn,authorization:str|None=Header(default=None)):
        uid=user(authorization); c=init_db()
        if not c.execute("SELECT 1 FROM synpora_saas_farms WHERE id=? AND user_id=?",(farm_id,uid)).fetchone(): raise HTTPException(404,"Farm not found")
        import random
        n=max(100,min(5000,int(x.samples))); rng=random.Random(int(x.seed))
        btc_sigma=0.20; gpu_sigma=0.20; energy_sigma=0.13
        strategies=list(_economics(x).keys()); regret={k:[] for k in strategies}; winners={k:0 for k in strategies}
        for _ in range(n):
            s=x.model_copy(update={
                "btc_hashprice_usd_ph_day":x.btc_hashprice_usd_ph_day*rng.lognormvariate(-0.5*btc_sigma*btc_sigma,btc_sigma),
                "gpu_hourly_usd":x.gpu_hourly_usd*rng.lognormvariate(-0.5*gpu_sigma*gpu_sigma,gpu_sigma),
                "energy_cost_eur_kwh":x.energy_cost_eur_kwh*rng.lognormvariate(-0.5*energy_sigma*energy_sigma,energy_sigma)})
            vals=_economics(s); optimum=max(vals.values())
            for k in strategies: regret[k].append(max(0,optimum-vals[k]))
            winners[max(vals,key=vals.get)]+=1
        out={}
        for k in strategies:
            rs=sorted(regret[k]); mean=sum(rs)/n; p95=rs[min(n-1,int(.95*n))]; out[k]={"mean_regret_eur_kwh":round(mean,5),"p95_regret_eur_kwh":round(p95,5),"max_regret_eur_kwh":round(rs[-1],5),"winner_probability":round(winners[k]/n,4)}
        safest=min(out,key=lambda k:out[k]["p95_regret_eur_kwh"])
        dominant_share=max(winners.values())/n if n else 0.0
        evidence_status="low_information_single_strategy_dominance" if dominant_share>=0.95 else "simulated_only_not_empirically_validated"
        return {"farm_id":farm_id,"samples":n,"seed":int(x.seed),"strategies":out,"lowest_tail_regret":safest,
                "regret_evidence_status":evidence_status,"regret_evidence_validated":False,
                "dominant_strategy_share":round(dominant_share,4),
                "method":"stochastic_regret_analysis",
                "shock_model":{"btc_sigma":btc_sigma,"gpu_sigma":gpu_sigma,"energy_sigma":energy_sigma,"mean_preserving":True},
                "recommendation_only":True,"hardware_write":False}

    class BacktestIn(BaseModel):
        min_samples: int=24
        max_snapshots: int=1000
        # Optional fixed site tariff enables an assumption-based backtest
        # when a complete historical site-price series is not available.
        energy_cost_eur_kwh: float|None=None

    @app.post("/api/v1/farms/{farm_id}/backtest")
    def backtest(farm_id:str,x:BacktestIn,authorization:str|None=Header(default=None)):
        uid=user(authorization); c=init_db()
        if not c.execute("SELECT 1 FROM synpora_saas_farms WHERE id=? AND user_id=?",(farm_id,uid)).fetchone():
            raise HTTPException(404,"Farm not found")
        _ensure_market_table(c)
        if x.energy_cost_eur_kwh is not None:
            try:
                tariff=float(x.energy_cost_eur_kwh)
                if not __import__("math").isfinite(tariff) or not -1.0<=tariff<=10.0:
                    raise ValueError("invalid fixed site tariff")
            except (TypeError,ValueError,OverflowError):
                raise HTTPException(422,"energy_cost_eur_kwh must be finite and between -1 and 10")
        else:
            tariff=None
        limit=max(2,min(5000,int(x.max_snapshots)))
        min_samples=max(1,min(500,int(x.min_samples)))
        raw=c.execute("SELECT ts,payload FROM market_snapshots ORDER BY ts DESC LIMIT ?",(limit,)).fetchall()
        observations=[]; excluded=0
        for row in reversed(raw):
            try:
                payload=json.loads(row[1] or "{}")
                eligible=(_snapshot_is_learning_eligible(payload) if tariff is None else _snapshot_is_market_ready(payload))
                if not isinstance(payload,dict) or not eligible:
                    excluded+=1
                    continue
                values={}
                valid=True
                for key in ("btc_hashprice_usd_ph_day","gpu_l40s_usd_hour","eur_usd"):
                    try:
                        value=float(payload[key])
                        if not __import__("math").isfinite(value) or value<=0:
                            valid=False; break
                        values[key]=value
                    except (KeyError,TypeError,ValueError):
                        valid=False; break
                if valid and tariff is not None:
                    values["site_energy_cost_eur_kwh"]=tariff
                elif valid:
                    try:
                        value=float(payload["site_energy_cost_eur_kwh"])
                        if not __import__("math").isfinite(value) or not -1.0<=value<=10.0:
                            valid=False
                        else:
                            values["site_energy_cost_eur_kwh"]=value
                    except (KeyError,TypeError,ValueError):
                        valid=False
                if not valid:
                    excluded+=1
                    continue
                def optional_number(key,default,minimum=0.000001,maximum=None):
                    try:
                        value=float(payload.get(key,default))
                        if not __import__("math").isfinite(value) or value<minimum or (maximum is not None and value>maximum):
                            return default
                        return value
                    except (TypeError,ValueError):
                        return default
                observations.append({"ts":float(row[0]),"values":values,
                    "gpu_power":optional_number("gpu_l40s_power_kw",0.35),
                    "gpu_utilization":optional_number("gpu_utilization",0.70,0.0,1.0),
                    "gpu_fee":optional_number("gpu_platform_fee",0.15,0.0,1.0)})
            except (TypeError,ValueError,json.JSONDecodeError):
                excluded+=1
        pairs=[]
        for i in range(len(observations)-1):
            current,nxt=observations[i],observations[i+1]
            if nxt["ts"]<=current["ts"]:
                continue
            def to_scenario(obs):
                v=obs["values"]
                return RiskScenarioIn(energy_cost_eur_kwh=v["site_energy_cost_eur_kwh"],
                    btc_hashprice_usd_ph_day=v["btc_hashprice_usd_ph_day"],
                    gpu_hourly_usd=v["gpu_l40s_usd_hour"],eur_usd=v["eur_usd"],
                    gpu_power_kw=obs["gpu_power"],gpu_utilization=obs["gpu_utilization"],
                    gpu_platform_fee=obs["gpu_fee"])
            predicted=_economics(to_scenario(current))
            actual=_economics(to_scenario(nxt))
            chosen=max(predicted,key=predicted.get)
            pairs.append({"chosen":chosen,"predicted":float(predicted[chosen]),"actual":float(actual[chosen]),
                "actual_best":float(max(actual.values())),"regret":float(max(0.0,max(actual.values())-actual[chosen])),
                "actual_best_strategy":max(actual,key=actual.get),"actual_values":actual,
                "from_ts":current["ts"],"to_ts":nxt["ts"]})
        n=len(pairs); strategies=("AI Compute","BTC Mining","Battery","Grid")
        benchmarks={}
        for name in strategies:
            vals=[p["actual_values"][name] for p in pairs]
            benchmarks[name]={"mean_next_period_value_eur_kwh":round(sum(vals)/len(vals),6) if vals else None,
                              "observations":len(vals)}
        mae=sum(abs(p["actual"]-p["predicted"]) for p in pairs)/n if n else None
        regret=sum(p["regret"] for p in pairs)/n if n else None
        accuracy=sum(1 for p in pairs if p["chosen"]==p["actual_best_strategy"])/n if n else None
        warnings=[]
        if n<min_samples:
            warnings.append(f"Need at least {min_samples} eligible walk-forward pairs; only {n} are available.")
        warnings.append("Strict walk-forward: strategy choice uses snapshot t; scoring uses the next eligible snapshot.")
        warnings.append("Reference, mixed, incomplete and unknown-provenance snapshots are excluded. Historical results do not guarantee future returns.")
        return {"farm_id":farm_id,"status":"insufficient_data" if n<min_samples else "evaluated",
            "method":"strict_walk_forward_next_snapshot_v1","eligible_snapshots":len(observations),
            "excluded_snapshots":excluded,"evaluated_pairs":n,"minimum_pairs_required":min_samples,
            "metrics":{"prediction_mae_eur_kwh":round(mae,6) if mae is not None else None,
                "mean_regret_eur_kwh":round(regret,6) if regret is not None else None,
                "strategy_selection_accuracy":round(accuracy,4) if accuracy is not None else None},
            "benchmark_by_strategy":benchmarks,
            "recent_evaluations":[{"from_timestamp":p["from_ts"],"to_timestamp":p["to_ts"],
                "chosen_strategy":p["chosen"],"predicted_value_eur_kwh":round(p["predicted"],6),
                "actual_next_value_eur_kwh":round(p["actual"],6),"actual_best_strategy":p["actual_best_strategy"],
                "regret_eur_kwh":round(p["regret"],6)} for p in pairs[-20:]],
            "warnings":warnings,"energy_cost_mode":"user_supplied_constant" if tariff is not None else "per_snapshot_verified_site_tariff",
            "energy_cost_eur_kwh":tariff,"recommendation_only":True,"hardware_write":False}

    class AuthIn(BaseModel):
        email: str = __import__("pydantic").Field(..., max_length=254)
        password: str

    # Perform a real PBKDF2 verification for unknown accounts as well, reducing
    # timing differences that could reveal whether an email is registered.
    _DUMMY_PASSWORD_HASH=_hash("synpora-invalid-login-dummy-password")
    class EmailTokenIn(BaseModel):
        token: str

    class PasswordResetRequestIn(BaseModel):
        email: str

    class PasswordResetConfirmIn(BaseModel):
        token: str
        new_password: str

    def _smtp_configuration():
        settings=_email_provider_settings()
        if not settings["configured"] or settings["provider"]!="smtp":
            raise RuntimeError("SMTP email delivery is not configured")
        return (settings["smtp_host"],settings["smtp_port"],settings["smtp_username"],
                settings["smtp_password"],settings["sender"],settings["public_url"])

    def _send_security_email(recipient,subject,body):
        settings=_email_provider_settings()
        if not settings["configured"]: raise RuntimeError("Email delivery is not configured")
        if settings["provider"]=="resend":
            _send_resend_email(settings["resend_key"],settings["sender"],recipient,subject,body)
            return
        import smtplib, ssl
        from email.message import EmailMessage
        host,port,username,password,sender,public_url=_smtp_configuration()
        message=EmailMessage()
        message["Subject"]=subject
        message["From"]=sender
        message["To"]=recipient
        message.set_content(body)
        if port==465:
            with smtplib.SMTP_SSL(host,port,timeout=10,context=ssl.create_default_context()) as smtp:
                smtp.login(username,password); smtp.send_message(message)
        else:
            with smtplib.SMTP(host,port,timeout=10) as smtp:
                smtp.ehlo(); smtp.starttls(context=ssl.create_default_context()); smtp.ehlo()
                smtp.login(username,password); smtp.send_message(message)

    def _send_security_email_safely(recipient,subject,body):
        # Send after the HTTP response; log only the exception class, never email
        # addresses, reset links, tokens, or provider error text.
        import logging
        try:
            _send_security_email(recipient,subject,body)
        except Exception as exc:
            logging.getLogger("synpora.auth_email").warning("Security email delivery failed (%s).",type(exc).__name__)

    def _issue_email_token(c,user_id,purpose,recipient):
        raw=secrets.token_urlsafe(32)
        now=time.time()
        lifetime=3600 if purpose=="verify_email" else 1800
        token_id=secrets.token_hex(16)
        digest=hashlib.sha256(raw.encode()).hexdigest()
        c.execute("DELETE FROM synpora_auth_tokens WHERE expires_at<? OR consumed_at<?",(now,now-86400))
        c.execute("UPDATE synpora_auth_tokens SET consumed_at=? WHERE user_id=? AND purpose=? AND consumed_at IS NULL",(now,user_id,purpose))
        c.execute("INSERT INTO synpora_auth_tokens(id,user_id,token_hash,purpose,expires_at,created_at,consumed_at) VALUES(?,?,?,?,?,?,NULL)",(token_id,user_id,digest,purpose,now+lifetime,now))
        base=os.getenv("SYNPORA_PUBLIC_URL","").strip().rstrip("/")
        return raw,base

    class FarmIn(BaseModel):
        name: str
    class AssetIn(BaseModel):
        name: str
        kind: str
        power_kw: float=0

    def user(authorization):
        if not authorization or not authorization.startswith("Bearer "): raise HTTPException(401,"Authentication required")
        token=authorization[7:]
        uid=_uid(token)
        version=_token_version(token)
        if not uid or version is None: raise HTTPException(401,"Invalid or expired token")
        c=init_db()
        try:
            row=c.execute("SELECT token_version FROM synpora_saas_users WHERE id=?",(uid,)).fetchone()
            if not row or int(row["token_version"])!=version:
                raise HTTPException(401,"Invalid or expired token")
        finally:
            c.close()
        return uid

    @app.post("/api/v1/auth/register")
    def register(x:AuthIn,background_tasks:BackgroundTasks):
        email=x.email.strip().lower()
        if len(email)<3 or "@" not in email or len(email)>254 or email.startswith("@") or email.endswith("@") or email.count("@")!=1:
            raise HTTPException(400,"Valid email required")
        if len(x.password)<8: raise HTTPException(400,"Password must be at least 8 characters")
        if len(x.password)>1024: raise HTTPException(400,"Password must be at most 1024 characters")
        if not _email_action_allowed(email,"register"):
            raise HTTPException(429,"Too many account creation attempts. Try again later.",headers={"Retry-After":"3600"})
        verification_required=os.getenv("SYNPORA_REQUIRE_EMAIL_VERIFICATION","1" if _database_required() else "0").strip().lower() in ("1","true","yes")
        if verification_required and not _email_provider_settings()["configured"]:
            raise HTTPException(503,"Email delivery is not configured; registration is temporarily unavailable")
        c=init_db(); uid=secrets.token_hex(12); farm_id=secrets.token_hex(12)
        try:
            # Account and initial farm must be created atomically; never leave a half-created account.
            with c.transaction():
                c.execute("INSERT INTO synpora_saas_users(id,email,password_hash,created_at,email_verified,token_version) VALUES(?,?,?,?,?,?)",(uid,email,_hash(x.password),time.time(),not (os.getenv("SYNPORA_REQUIRE_EMAIL_VERIFICATION","1" if _database_required() else "0").strip().lower() in ("1","true","yes")),0))
                c.execute("INSERT INTO synpora_saas_farms VALUES(?,?,?,?)",(farm_id,uid,"My first farm",time.time()))
        except Exception as e:
            message=str(e).lower()
            if "unique" in message or "duplicate key" in message or "synpora_saas_users.email" in message:
                raise HTTPException(409,"Email already registered")
            raise HTTPException(503,"Registration temporarily unavailable")
        if verification_required:
            try:
                token_row=init_db()
                try:
                    raw,base=_issue_email_token(token_row,uid,"verify_email",email)
                    token_row.commit()
                finally: token_row.close()
                background_tasks.add_task(_send_security_email_safely,email,"Verify your SYNPORA email",f"Verify your SYNPORA account using this one-time link: {base}/verify-email?token={raw}\nThe link expires in 60 minutes. If you did not create this account, ignore this message.")
            except Exception:
                raise HTTPException(503,"Account created but verification could not be initialized. Use the resend-verification endpoint.")
            return {"verification_required":True,"message":"Check your email to verify your account.","user":{"id":uid,"email":email},"farm":{"id":farm_id,"name":"My first farm"}}
        return {"token":_token(uid),"user":{"id":uid,"email":email},"farm":{"id":farm_id,"name":"My first farm"}}

    @app.post("/api/v1/auth/login")
    def login(x:AuthIn):
        email=x.email.strip().lower()
        if not email or len(email)>254:
            raise HTTPException(400,"Valid email required")
        if len(x.password)>1024:
            raise HTTPException(400,"Password must be at most 1024 characters")
        # Hash the key so the limiter's in-memory index is not a list of raw email addresses.
        key=hashlib.sha256(email.encode("utf-8")).hexdigest()
        if not _login_allowed(key):
            raise HTTPException(429,"Too many login attempts. Try again in a few minutes.",headers={"Retry-After":str(_LOGIN_LOCKOUT_SECONDS)})
        c=init_db(); row=c.execute("SELECT * FROM synpora_saas_users WHERE email=?",(email,)).fetchone()
        stored_hash=row["password_hash"] if row else _DUMMY_PASSWORD_HASH
        password_ok=_verify(x.password,stored_hash)
        if not row or not password_ok:
            _login_failed(key)
            raise HTTPException(401,"Invalid credentials")
        if os.getenv("SYNPORA_REQUIRE_EMAIL_VERIFICATION","1" if _database_required() else "0").strip().lower() in ("1","true","yes") and not bool(row["email_verified"]):
            raise HTTPException(403,"Email verification required")
        _shared_login_state(key,"success")
        with _login_limit_lock:
            _login_failures.pop(key,None)
        try: c.close()
        except Exception: pass
        return {"token":_token(row["id"],int(row["token_version"])),"user":{"id":row["id"],"email":row["email"]}}

    @app.post("/api/v1/auth/verify-email")
    def verify_email(x:EmailTokenIn):
        if not x.token or len(x.token)>512: raise HTTPException(400,"Invalid or expired token")
        c=init_db()
        try:
            digest=hashlib.sha256(x.token.encode()).hexdigest()
            row=c.execute("SELECT id,user_id,expires_at FROM synpora_auth_tokens WHERE token_hash=? AND purpose='verify_email' AND consumed_at IS NULL",(digest,)).fetchone()
            if not row or float(row["expires_at"])<=time.time(): raise HTTPException(400,"Invalid or expired token")
            with c.transaction():
                consumed=c.execute("UPDATE synpora_auth_tokens SET consumed_at=? WHERE id=? AND consumed_at IS NULL",(time.time(),row["id"]))
                if consumed.rowcount!=1: raise HTTPException(400,"Invalid or expired token")
                c.execute("UPDATE synpora_saas_users SET email_verified=? WHERE id=?",(True,row["user_id"]))
            return {"verified":True,"message":"Email verified. You can now sign in."}
        finally: c.close()

    @app.post("/api/v1/auth/resend-verification")
    def resend_verification(x:PasswordResetRequestIn,background_tasks:BackgroundTasks):
        email=x.email.strip().lower()
        # Bound user-controlled input before hashing or touching the database.
        if len(email)>254:
            return {"accepted":True,"message":"If the account needs verification, instructions will be sent."}
        # Deliberately return the same response regardless of whether the account exists.
        if not _email_action_allowed(email,"verify_resend"):
            return {"accepted":True,"message":"If the account needs verification, instructions will be sent."}
        try:
            c=init_db()
            try:
                row=c.execute("SELECT id,email_verified FROM synpora_saas_users WHERE email=?",(email,)).fetchone()
                if row and not bool(row["email_verified"]):
                    raw,base=_issue_email_token(c,row["id"],"verify_email",email)
                    c.commit()
                    background_tasks.add_task(_send_security_email_safely,email,"Verify your SYNPORA email",f"Verify your account: {base}/verify-email?token={raw}\nThe link expires in 60 minutes.")
            finally: c.close()
        except Exception:
            # Do not leak account existence or provider details.
            pass
        return {"accepted":True,"message":"If the account needs verification, instructions will be sent."}

    @app.post("/api/v1/auth/password-reset/request")
    def request_password_reset(x:PasswordResetRequestIn,background_tasks:BackgroundTasks):
        email=x.email.strip().lower()
        # Return the same public response for oversized inputs to avoid account enumeration.
        if len(email)>254:
            return {"accepted":True,"message":"If the account exists, reset instructions will be sent."}
        if not _email_action_allowed(email,"password_reset"):
            return {"accepted":True,"message":"If the account exists, reset instructions will be sent."}
        try:
            c=init_db()
            try:
                row=c.execute("SELECT id FROM synpora_saas_users WHERE email=?",(email,)).fetchone()
                if row:
                    raw,base=_issue_email_token(c,row["id"],"reset_password",email)
                    c.commit()
                    background_tasks.add_task(_send_security_email_safely,email,"Reset your SYNPORA password",f"Reset your password using this one-time link: {base}/reset-password?token={raw}\nThe link expires in 30 minutes. If you did not request this, ignore this message.")
            finally: c.close()
        except Exception:
            pass
        return {"accepted":True,"message":"If the account exists, reset instructions will be sent."}

    @app.post("/api/v1/auth/password-reset/confirm")
    def confirm_password_reset(x:PasswordResetConfirmIn):
        if len(x.new_password)<8 or len(x.new_password)>1024:
            raise HTTPException(400,"Password must be 8–1024 characters")
        if not x.token or len(x.token)>512: raise HTTPException(400,"Invalid or expired token")
        digest=hashlib.sha256(x.token.encode()).hexdigest()
        c=init_db()
        try:
            row=c.execute("SELECT id,user_id,expires_at FROM synpora_auth_tokens WHERE token_hash=? AND purpose='reset_password' AND consumed_at IS NULL",(digest,)).fetchone()
            if not row or float(row["expires_at"])<=time.time(): raise HTTPException(400,"Invalid or expired token")
            now=time.time()
            with c.transaction():
                consumed=c.execute("UPDATE synpora_auth_tokens SET consumed_at=? WHERE id=? AND consumed_at IS NULL",(now,row["id"]))
                if consumed.rowcount!=1: raise HTTPException(400,"Invalid or expired token")
                c.execute("UPDATE synpora_saas_users SET password_hash=?,token_version=token_version+1 WHERE id=?",(_hash(x.new_password),row["user_id"]))
                c.execute("UPDATE synpora_auth_tokens SET consumed_at=? WHERE user_id=? AND purpose='reset_password' AND consumed_at IS NULL",(now,row["user_id"]))
            return {"password_reset":True,"message":"Password updated. Sign in with your new password."}
        finally: c.close()

    @app.get("/api/v1/auth/me")
    def me(authorization:str|None=Header(default=None)):
        uid=user(authorization); c=init_db(); row=c.execute("SELECT id,email,created_at FROM synpora_saas_users WHERE id=?",(uid,)).fetchone()
        if not row: raise HTTPException(404,"User not found")
        return dict(row)

    @app.get("/api/v1/farms")
    def farms(authorization:str|None=Header(default=None)):
        uid=user(authorization); c=init_db()
        return [dict(r) for r in c.execute("SELECT id,name,created_at FROM synpora_saas_farms WHERE user_id=? ORDER BY created_at",(uid,)).fetchall()]

    @app.post("/api/v1/farms")
    def create_farm(x:FarmIn,authorization:str|None=Header(default=None)):
        uid=user(authorization); c=init_db(); fid=secrets.token_hex(12)
        c.execute("INSERT INTO synpora_saas_farms VALUES(?,?,?,?)",(fid,uid,x.name.strip()[:120] or "Farm",time.time()))
        try: c.commit()
        except Exception: pass
        return {"id":fid,"name":x.name.strip()[:120] or "Farm"}

    @app.get("/api/v1/farms/{farm_id}/assets")
    def assets(farm_id:str,authorization:str|None=Header(default=None)):
        uid=user(authorization); c=init_db()
        ok=c.execute("SELECT 1 FROM synpora_saas_farms WHERE id=? AND user_id=?",(farm_id,uid)).fetchone()
        if not ok: raise HTTPException(404,"Farm not found")
        return [dict(r) for r in c.execute("SELECT id,name,kind,power_kw,created_at FROM synpora_saas_assets WHERE farm_id=? ORDER BY created_at",(farm_id,)).fetchall()]

    @app.post("/api/v1/farms/{farm_id}/assets")
    def create_asset(farm_id:str,x:AssetIn,authorization:str|None=Header(default=None)):
        uid=user(authorization)
        name=x.name.strip()
        kind=x.kind.strip().upper()
        if not name or len(name)>120:
            raise HTTPException(422,"Asset name must contain 1 to 120 characters")
        if kind not in {"GPU","BTC","ASIC"}:
            raise HTTPException(422,"Asset kind must be GPU, BTC, or ASIC")
        _validate_numeric_inputs(x)
        if x.power_kw<0:
            raise HTTPException(422,"power_kw must be zero or greater")
        c=init_db()
        ok=c.execute("SELECT 1 FROM synpora_saas_farms WHERE id=? AND user_id=?",(farm_id,uid)).fetchone()
        if not ok: raise HTTPException(404,"Farm not found")
        aid=secrets.token_hex(12); c.execute("INSERT INTO synpora_saas_assets VALUES(?,?,?,?,?,?)",(aid,farm_id,name,kind,x.power_kw,time.time()))
        try: c.commit()
        except Exception: pass
        return {"id":aid,"name":name,"kind":kind,"power_kw":x.power_kw}

    @app.get("/api/v1/system/database")
    def database():
        return {"persistent_database":"postgresql" if DB_URL else "sqlite_fallback","configured":bool(DB_URL)}

    # Prevent the packaged legacy model endpoint from raising NameError until
    # its registry implementation is restored and covered by a package-level test.
    _install_models_route_guard(app)

    # Prefer these explicit SaaS API handlers over legacy duplicate routes,
    # and keep the frontend root mount last so it cannot shadow API methods.
    try:
        from starlette.routing import Mount
        all_routes=list(app.router.routes)
        root_mounts=[r for r in all_routes if isinstance(r,Mount) and r.path in ("", "/")]
        new_routes=[r for r in all_routes if id(r) not in original_route_ids and r not in root_mounts]
        existing_routes=[r for r in all_routes if id(r) in original_route_ids and r not in root_mounts]
        app.router.routes=new_routes+existing_routes+root_mounts
    except Exception:
        pass

    # Ensure the market schema exists before the service accepts traffic. Existing
    # columns are preserved; PostgreSQL migration statements are idempotent.
    schema_connection=init_db()
    try:
        _ensure_market_table(schema_connection)
    finally:
        schema_connection.close()
    return app
