from fastapi import APIRouter, Request, Depends, Body
from fastapi.responses import JSONResponse
from ..schemas import Resp
from ..auth import (
    login, logout, get_current_user, require_admin,
    list_users, create_user, update_user, delete_user, change_password,
    LOCKOUT_MINUTES,
)

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/login")
def do_login(request: Request, username: str = Body(...), password: str = Body(...)):
    client_ip = request.client.host if request.client else ""
    result = login(username, password, client_ip)
    if not result:
        return Resp(code=1, msg="账号或密码错误，或账号已被禁用")
    if result.get("error") == "locked":
        remaining = result.get("remaining_minutes", LOCKOUT_MINUTES)
        return Resp(code=3, msg=f"密码连续错误已锁定，请 {remaining} 分钟后再试")
    resp = JSONResponse(content={"code": 0, "msg": "ok", "data": result})
    resp.set_cookie(key="token", value=result["token"], httponly=True, max_age=86400, samesite="strict")
    return resp


@router.post("/logout")
def do_logout(request: Request):
    token = request.cookies.get("token") or request.headers.get("X-Token")
    if token:
        logout(token)
    resp = JSONResponse(content={"code": 0, "msg": "ok", "data": None})
    resp.delete_cookie("token")
    return resp


@router.get("/me")
def me(user: dict = Depends(get_current_user)):
    return Resp(data=user)


@router.post("/change-password")
def do_change_password(
    old_password: str = Body(""),
    new_password: str = Body(...),
    confirm_password: str = Body(...),
    user: dict = Depends(get_current_user),
):
    if new_password != confirm_password:
        return Resp(code=1, msg="两次输入的新密码不一致")
    result = change_password(user["username"], old_password, new_password)
    if not result["ok"]:
        return Resp(code=1, msg=result["msg"])
    return Resp(msg="密码修改成功")


@router.get("/users")
def admin_list_users(user: dict = Depends(require_admin)):
    return Resp(data=list_users())


@router.post("/users")
def admin_create_user(
    username: str = Body(...),
    password: str = Body(...),
    role: str = Body("user"),
    user: dict = Depends(require_admin),
):
    if role not in ("user", "admin"):
        return Resp(code=1, msg="role 只能是 user 或 admin")
    if len(password) < 6:
        return Resp(code=1, msg="密码至少 6 位")
    ok = create_user(username, password, role)
    if not ok:
        return Resp(code=1, msg="用户名已存在")
    return Resp(data={"username": username, "role": role})


@router.put("/users/{user_id}")
def admin_update_user(
    user_id: str,
    password: str = Body(None),
    role: str = Body(None),
    is_active: int = Body(None),
    user: dict = Depends(require_admin),
):
    if password and len(password) < 6:
        return Resp(code=1, msg="密码至少 6 位")
    if role and role not in ("user", "admin"):
        return Resp(code=1, msg="role 只能是 user 或 admin")
    ok = update_user(user_id, password, role, is_active)
    if not ok:
        return Resp(code=1, msg="用户不存在")
    return Resp(msg="已更新")


@router.delete("/users/{user_id}")
def admin_delete_user(user_id: str, user: dict = Depends(require_admin)):
    ok = delete_user(user_id)
    if not ok:
        return Resp(code=1, msg="无法删除（用户不存在或为唯一管理员）")
    return Resp(msg="已删除")
