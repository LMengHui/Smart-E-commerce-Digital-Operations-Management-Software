import hashlib
import hmac
import secrets
import time
from storage import one, execute, rows
from util import now, text

SESSIONS = {}
SESSION_TTL = 8 * 60 * 60
PERMISSIONS = {
    "admin": {"*"},
    "operator": {
        "dashboard",
        "shops.read",
        "products.read",
        "products.write",
        "inventory.read",
        "inventory.write",
        "orders.read",
        "orders.write",
        "tickets.read",
        "tickets.write",
        "reviews.read",
        "reviews.write",
        "competitors.read",
        "competitors.write",
        "campaigns.read",
        "campaigns.write",
        "tasks.read",
        "tasks.write",
        "templates.read",
        "templates.write",
        "reports.read",
        "messages.write",
    },
}


def hash_password(password, salt=None):
    salt = salt or secrets.token_hex(16)
    value = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt.encode("ascii"), 180000
    ).hex()
    return salt + ":" + value


def verify_password(password, stored):
    try:
        salt, expected = stored.split(":", 1)
    except ValueError:
        return hmac.compare_digest(password, stored)
    actual = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt.encode("ascii"), 180000
    ).hex()
    return hmac.compare_digest(actual, expected)


def login(username, password):
    username = text(username, "用户名", 50)
    user = one("SELECT * FROM users WHERE username=? AND active=1", (username,))
    if not user or not verify_password(str(password), user["password"]):
        raise ValueError("用户名或密码不正确")
    token = secrets.token_urlsafe(32)
    SESSIONS[token] = {
        "user_id": user["id"],
        "username": user["username"],
        "name": user["name"],
        "role": user["role"],
        "expires": time.time() + SESSION_TTL,
    }
    return {"token": token, "user": public_user(user)}


def public_user(user):
    permissions = PERMISSIONS.get(user["role"], set())
    return {
        "id": user["id"],
        "username": user["username"],
        "name": user["name"],
        "role": user["role"],
        "permissions": sorted(permissions),
    }


def session(token):
    if not token:
        return None
    value = SESSIONS.get(token)
    if not value:
        return None
    if value["expires"] < time.time():
        SESSIONS.pop(token, None)
        return None
    value["expires"] = time.time() + SESSION_TTL
    return value


def logout(token):
    if token:
        SESSIONS.pop(token, None)


def permitted(user, permission):
    if not user:
        return False
    return "*" in PERMISSIONS.get(user["role"], set()) or permission in PERMISSIONS.get(
        user["role"], set()
    )


def require(user, permission):
    if not user:
        raise PermissionError("登录状态已失效，请重新登录")
    if not permitted(user, permission):
        raise PermissionError("当前账号没有该操作权限")


def record(actor, action, target_type, target_id, detail=""):
    execute(
        "INSERT INTO audit_logs(actor,action,target_type,target_id,detail,created_at) VALUES(?,?,?,?,?,?)",
        (actor, action, target_type, target_id, detail, now()),
    )


def audit_list(query):
    limit = max(1, min(int(query.get("limit", 100)), 500))
    return rows("SELECT * FROM audit_logs ORDER BY id DESC LIMIT ?", (limit,))


def users():
    return rows("SELECT id,username,name,role,active,created_at FROM users ORDER BY id")


def change_password(user_id, current, new):
    current = str(current or "")
    new = str(new or "")
    user = one("SELECT * FROM users WHERE id=?", (user_id,))
    if not user or not verify_password(current, user["password"]):
        raise ValueError("当前密码不正确")
    if len(new) < 8 or len(new) > 128:
        raise ValueError("新密码长度应为 8 至 128 个字符")
    execute("UPDATE users SET password=? WHERE id=?", (hash_password(new), user_id))
    for token, value in list(SESSIONS.items()):
        if value["user_id"] == user_id:
            SESSIONS.pop(token, None)
