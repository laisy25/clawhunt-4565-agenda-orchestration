"""EVT-09 鉴权组件的桩。

EVT-09 交付前用它约定的桩：请求头 X-Actor 带操作人，X-Roles 带角色（逗号分隔）。
真正接入时把 current_actor 换成 EVT-09 的依赖即可，其余代码不用改。
"""
from __future__ import annotations

from dataclasses import dataclass

from fastapi import Header


@dataclass
class Principal:
    actor: str
    roles: list[str]

    def has(self, role: str) -> bool:
        return role in self.roles or "admin" in self.roles


async def current_actor(
    x_actor: str | None = Header(default=None),
    x_roles: str | None = Header(default=None),
) -> Principal:
    actor = (x_actor or "节目统筹").strip() or "节目统筹"
    roles = [r.strip() for r in (x_roles or "planner").split(",") if r.strip()]
    return Principal(actor=actor, roles=roles)
