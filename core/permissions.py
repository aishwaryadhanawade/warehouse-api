from rest_framework.permissions import BasePermission


class _RolePermission(BasePermission):
    allowed_roles: tuple[str, ...] = ()

    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_authenticated and user.is_active and user.role in self.allowed_roles)


class IsAdminRole(_RolePermission):
    allowed_roles = ("admin",)


class IsTechnicianOrAdmin(_RolePermission):
    allowed_roles = ("technician", "admin")


class IsAuditorOrAdmin(_RolePermission):
    allowed_roles = ("auditor", "admin")
