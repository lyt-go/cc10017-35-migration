"""业务路由汇总：所有模块共用一套资源路由，由领域服务完成分派。"""
from __future__ import annotations

from app.routers import coordinate_reference, resource

# 固定路径的坐标参考接口必须排在通用 /api/{module} 资源路由之前。
ROUTERS = [coordinate_reference, resource]
