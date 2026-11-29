"""UC17 – Xác thực người dùng (SSO giả lập) + Đăng ký tài khoản sinh viên (@hcmut.edu.vn) + phân quyền."""
from functools import wraps

from flask import redirect, request, session, url_for

from data import mock_data as db
from services import audit_service, notification_service
from services.errors import (
    ACCESS_DENIED,
    INVALID_CREDENTIALS,
    INVALID_EMAIL_DOMAIN,
    INVALID_PARAMETERS,
    SSO_UNAVAILABLE,
    USER_EXISTS,
    ServiceError,
)

ALLOWED_ROLES = ("STUDENT", "OPERATOR")
STUDENT_EMAIL_DOMAIN = "@hcmut.edu.vn"
SSO_AVAILABLE = True   # đổi thành False để demo lỗi SSO không khả dụng (Hình 14)


def _sessionPayload(user):
    return {
        "id": user["id"],
        "username": user.get("username") or user["email"].split("@", 1)[0],
        "name": user["name"],
        "email": user["email"],
        "role": user["role"],
    }


def authenticate(identifier, password):
    """UC17: Xác thực bằng email hoặc username, ghi AuditLog."""
    if not SSO_AVAILABLE:
        raise ServiceError(SSO_UNAVAILABLE, "Dịch vụ xác thực hiện không khả dụng. Vui lòng thử lại sau.")

    ident = (identifier or "").strip().lower()
    user = next(
        (
            u for u in db.USERS
            if (u.get("email", "").lower() == ident or u.get("username", "").lower() == ident)
            and u["password"] == password
        ),
        None,
    )
    if not user:
        raise ServiceError(INVALID_CREDENTIALS, "Sai email hoặc mật khẩu.")
    if user["role"] not in ALLOWED_ROLES:
        raise ServiceError(ACCESS_DENIED, "Không đủ quyền truy cập. Vui lòng liên hệ Đơn vị vận hành.")
    if user["role"] == "STUDENT" and not user.get("email", "").lower().endswith(STUDENT_EMAIL_DOMAIN):
        raise ServiceError(
            INVALID_EMAIL_DOMAIN,
            f"Tài khoản sinh viên bắt buộc sử dụng email trường ({STUDENT_EMAIL_DOMAIN}).",
        )

    audit_service.record(user["id"], "LOGIN", user["role"], f"ident={ident}")
    db.saveState()
    return _sessionPayload(user)


def registerStudent(name, username, email, password, confirmPassword=None):
    """Đăng ký tài khoản Sinh viên mới (yêu cầu email đuôi @hcmut.edu.vn) và lưu vào data/user.json."""
    if not SSO_AVAILABLE:
        raise ServiceError(SSO_UNAVAILABLE, "Dịch vụ xác thực hiện không khả dụng. Vui lòng thử lại sau.")

    cleanName = (name or "").strip()
    cleanUsername = (username or "").strip()
    cleanEmail = (email or "").strip().lower()
    cleanPassword = password or ""

    if len(cleanName) < 2:
        raise ServiceError(INVALID_PARAMETERS, "Vui lòng nhập họ và tên hợp lệ.")
    if len(cleanUsername) < 3 or " " in cleanUsername:
        raise ServiceError(INVALID_PARAMETERS, "Tên đăng nhập phải từ 3 ký tự trở lên và không có khoảng trắng.")
    if "@" not in cleanEmail or not cleanEmail.endswith(STUDENT_EMAIL_DOMAIN) or len(cleanEmail.split("@", 1)[0]) < 1:
        raise ServiceError(
            INVALID_EMAIL_DOMAIN,
            f"Vui lòng đăng ký bằng email sinh viên trường ({STUDENT_EMAIL_DOMAIN}).",
        )
    if len(cleanPassword) < 6:
        raise ServiceError(INVALID_PARAMETERS, "Mật khẩu phải có ít nhất 6 ký tự.")
    if confirmPassword is not None and cleanPassword != confirmPassword:
        raise ServiceError(INVALID_PARAMETERS, "Mật khẩu xác nhận không khớp.")

    with db.DATA_LOCK:
        duplicate = any(
            u.get("email", "").lower() == cleanEmail
            or u.get("username", "").lower() == cleanUsername.lower()
            for u in db.USERS
        )
        if duplicate:
            raise ServiceError(USER_EXISTS, "Email hoặc tên đăng nhập đã tồn tại.")

        userId = f"SV-{len(db.USERS) + 1:04d}"
        newUser = {
            "id": userId,
            "username": cleanUsername,
            "name": cleanName,
            "email": cleanEmail,
            "password": cleanPassword,
            "role": "STUDENT",
        }
        db.USERS.append(newUser)

    db.saveUsers()
    notification_service.notifyStudent(
        userId,
        "Chào mừng đến với E-Hub ĐHQG-HCM",
        f"Tài khoản {cleanEmail} đã được tạo thành công.",
        notifType="WELCOME",
        details={
            "Mã tài khoản": userId,
            "Tên đăng nhập": cleanUsername,
            "Email trường": cleanEmail,
        },
        titleEn="Welcome to E-Hub VNU-HCM",
        summaryEn=f"Account {cleanEmail} was created successfully.",
        detailsEn={
            "Account ID": userId,
            "Username": cleanUsername,
            "University Email": cleanEmail,
        },
    )
    notification_service.notifyOperators(
        f"Tài khoản sinh viên mới: {cleanName}",
        f"{cleanEmail} vừa đăng ký tài khoản trên hệ thống.",
        notifType="SYSTEM",
        details={"Mã SV": userId, "Username": cleanUsername, "Email": cleanEmail},
        titleEn=f"New student account: {cleanName}",
        summaryEn=f"{cleanEmail} just registered on the platform.",
        detailsEn={"Student ID": userId, "Username": cleanUsername, "Email": cleanEmail},
    )
    audit_service.record(userId, "REGISTER", "STUDENT", f"email={cleanEmail}")
    db.saveState()
    return _sessionPayload(newUser)


def loginRequired(role=None):
    """Dùng trên route:  @loginRequired()  hoặc  @loginRequired("OPERATOR")"""
    def decorator(view):
        @wraps(view)
        def wrapper(*args, **kwargs):
            user = session.get("user")
            if not user:
                loginEndpoint = "auth.operatorLogin" if role == "OPERATOR" else "auth.login"
                return redirect(url_for(loginEndpoint, next=request.path))
            if role and user["role"] != role:
                return redirect(url_for("auth.denied"))
            return view(*args, **kwargs)
        return wrapper
    return decorator
