from __future__ import annotations

import time
from collections import defaultdict

from pymongo.database import Database

from app.database import as_str_id, id_candidates, id_in_candidates, new_id
from app.exceptions import BusinessException
from app.models import (
    AddDepartmentUserRequest,
    DepartmentRequest,
    DepartmentResponse,
    DepartmentTreeResponse,
    DepartmentUserResponse,
    RemoveDepartmentUserRequest,
    SetDepartmentUsersRequest,
)


class DepartmentService:
    def __init__(self, db: Database) -> None:
        self.db = db
        self.departments = db["department"]
        self.department_users = db["department_user"]
        self.users = db["user"]

    def soa(self) -> DepartmentTreeResponse:
        # 一次性拉全量部门与成员，再在内存中组装树，减少数据库往返。
        all_departments = list(self.departments.find({}))

        leader_ids = {item.get("leaderId") for item in all_departments if item.get("leaderId")}
        leader_map = {
            as_str_id(user.get("_id")): user.get("name", "")
            for user in self.users.find({"_id": {"$in": id_in_candidates(list(leader_ids))}})
        }

        all_dep_users = list(self.department_users.find({}))
        all_user_ids = {item.get("userId") for item in all_dep_users}
        user_map = {
            as_str_id(user.get("_id")): user.get("name", "")
            for user in self.users.find({"_id": {"$in": id_in_candidates(list(all_user_ids))}})
        }

        dep_user_count_map: dict[str, int] = defaultdict(int)
        dep_users_map: dict[str, list[DepartmentUserResponse]] = defaultdict(list)
        for item in all_dep_users:
            dep_id = item.get("depId")
            dep_user_count_map[dep_id] += 1
            dep_users_map[dep_id].append(
                DepartmentUserResponse(
                    id=item.get("_id"),
                    userId=item.get("userId"),
                    depId=item.get("depId"),
                    userName=user_map.get(item.get("userId"), ""),
                )
            )

        group_dep: dict[str, list[DepartmentResponse]] = defaultdict(list)
        root_dep: list[DepartmentResponse] = []

        for dep in all_departments:
            dep_resp = self._build_department_response(dep)
            if dep.get("leaderId") in leader_map:
                dep_resp.leader = leader_map.get(dep.get("leaderId"))
            dep_resp.count = dep_user_count_map.get(dep.get("_id"), 0)
            dep_resp.users = dep_users_map.get(dep.get("_id"), [])

            parent_path = dep.get("parentPath")
            if not parent_path:
                root_dep.append(dep_resp)
            else:
                group_dep[parent_path].append(dep_resp)

        self._build_tree(root_dep, group_dep)
        return DepartmentTreeResponse(child=root_dep)

    def info(self, dep_id: str) -> DepartmentResponse:
        department = self.departments.find_one({"_id": {"$in": id_candidates(dep_id)}})
        if not department:
            raise BusinessException("department does not exist")

        leader = self.users.find_one({"_id": {"$in": id_candidates(department.get("leaderId"))}})
        if not leader:
            raise BusinessException("department leader does not exist")

        response = self._build_department_response(department)
        response.leader = leader.get("name", "")
        return response

    def create(self, request: DepartmentRequest) -> None:
        existing_dep = self.departments.find_one({"name": request.name})
        if existing_dep:
            raise BusinessException("department already exists")

        parent_path = ""
        if request.parentId:
            parent_dep = self.departments.find_one({"_id": {"$in": id_candidates(request.parentId)}})
            if not parent_dep:
                raise BusinessException("parent department does not exist")
            # parentPath 用冒号链路存储祖先路径，便于快速做层级判断。
            parent_path = self._build_parent_path(parent_dep.get("parentPath"), as_str_id(parent_dep.get("_id")))

        now = int(time.time())
        dep_id = new_id()
        self.departments.insert_one(
            {
                "_id": dep_id,
                "name": request.name,
                "parentId": request.parentId,
                "parentPath": parent_path,
                "level": request.level if request.level is not None else 0,
                "leaderId": request.leaderId,
                "count": 1,
                "createAt": now,
            }
        )

        self.add_department_user(AddDepartmentUserRequest(depId=dep_id, userId=request.leaderId))

    def edit(self, request: DepartmentRequest) -> None:
        if not request.id:
            raise BusinessException("department id cannot be empty")

        department = self.departments.find_one({"_id": {"$in": id_candidates(request.id)}})
        if not department:
            raise BusinessException("department does not exist")

        existing_dep = self.departments.find_one({"name": request.name})
        if existing_dep and existing_dep.get("_id") != request.id:
            raise BusinessException("department already exists")

        self.departments.update_one(
            {"_id": department.get("_id")},
            {
                "$set": {
                    "name": request.name,
                    "parentId": request.parentId,
                    "level": request.level if request.level is not None else department.get("level"),
                    "leaderId": request.leaderId,
                }
            },
        )

    def delete(self, dep_id: str) -> None:
        department = self.departments.find_one({"_id": {"$in": id_candidates(dep_id)}})
        if not department:
            return

        dep_users = list(self.department_users.find({"depId": dep_id}))
        if not dep_users:
            self.departments.delete_one({"_id": department.get("_id")})
            return

        if len(dep_users) > 1 or dep_users[0].get("userId") != department.get("leaderId"):
            raise BusinessException("department still has users")

        leader_id = department.get("leaderId")

        for item in dep_users:
            if item.get("userId") == leader_id:
                self.department_users.delete_one({"_id": item.get("_id")})
                break

        parent_path = department.get("parentPath")
        if parent_path:
            parent_ids = self._parse_parent_path(parent_path)
            all_user_deps = list(self.department_users.find({}))
            leader_dep_ids = {
                item.get("depId")
                for item in all_user_deps
                if item.get("userId") == leader_id and item.get("depId") != dep_id
            }

            if not leader_dep_ids:
                for parent_id in parent_ids:
                    parent_dep_users = list(self.department_users.find({"depId": parent_id}))
                    for parent_dep_user in parent_dep_users:
                        if parent_dep_user.get("userId") == leader_id:
                            self.department_users.delete_one({"_id": parent_dep_user.get("_id")})
                            break
            else:
                all_deps = {as_str_id(item.get("_id")): item for item in self.departments.find({})}
                parent_ids.reverse()

                for parent_id in parent_ids:
                    still_under_this_parent = False
                    for leader_dep_id in list(leader_dep_ids):
                        if leader_dep_id == parent_id:
                            continue

                        leader_dep = all_deps.get(leader_dep_id)
                        if not leader_dep:
                            continue

                        parent_path_value = leader_dep.get("parentPath") or ""
                        if parent_id in parent_path_value or parent_id == leader_dep.get("parentId"):
                            still_under_this_parent = True
                            break

                    if not still_under_this_parent:
                        parent_dep_users = list(self.department_users.find({"depId": parent_id}))
                        for parent_dep_user in parent_dep_users:
                            if parent_dep_user.get("userId") == leader_id:
                                self.department_users.delete_one({"_id": parent_dep_user.get("_id")})
                                leader_dep_ids.discard(parent_id)
                                break

        self.departments.delete_one({"_id": department.get("_id")})

    def set_department_users(self, request: SetDepartmentUsersRequest) -> None:
        department = self.departments.find_one({"_id": {"$in": id_candidates(request.depId)}})
        if not department:
            raise BusinessException("department does not exist")

        current_dep_users = list(self.department_users.find({"depId": request.depId}))
        current_user_set = {item.get("userId") for item in current_dep_users}
        new_user_set = set(request.userIds or [])

        for item in current_dep_users:
            user_id = item.get("userId")
            if user_id not in new_user_set:
                if user_id == department.get("leaderId"):
                    continue
                try:
                    self.remove_department_user(RemoveDepartmentUserRequest(depId=request.depId, userId=user_id))
                except Exception:
                    continue

        for user_id in new_user_set:
            if user_id not in current_user_set:
                try:
                    self.add_department_user(AddDepartmentUserRequest(depId=request.depId, userId=user_id))
                except Exception as exc:
                    if "already in this department" in str(exc):
                        continue
                    continue

    def add_department_user(self, request: AddDepartmentUserRequest) -> None:
        department = self.departments.find_one({"_id": {"$in": id_candidates(request.depId)}})
        if not department:
            raise BusinessException("department does not exist")

        user = self.users.find_one({"_id": {"$in": id_candidates(request.userId)}})
        if not user:
            raise BusinessException("user does not exist")

        dep_users = list(self.department_users.find({"depId": request.depId}))
        for item in dep_users:
            if item.get("userId") == request.userId:
                raise BusinessException("user already in this department")

        self.department_users.insert_one({"_id": new_id(), "depId": request.depId, "userId": request.userId})

        parent_path = department.get("parentPath")
        if parent_path:
            parent_ids = self._parse_parent_path(parent_path)
            for parent_id in parent_ids:
                exists = self.department_users.find_one({"depId": parent_id, "userId": request.userId})
                if not exists:
                    self.department_users.insert_one({"_id": new_id(), "depId": parent_id, "userId": request.userId})

    def remove_department_user(self, request: RemoveDepartmentUserRequest) -> None:
        department = self.departments.find_one({"_id": {"$in": id_candidates(request.depId)}})
        if not department:
            raise BusinessException("department does not exist")

        if request.userId == department.get("leaderId"):
            raise BusinessException("cannot remove department leader")

        target_dep_user = self.department_users.find_one({"depId": request.depId, "userId": request.userId})
        if not target_dep_user:
            raise BusinessException("user not in this department")

        self.department_users.delete_one({"_id": target_dep_user.get("_id")})

        parent_path = department.get("parentPath")
        if parent_path:
            # 同步清理父部门映射，但要保留用户在其他支线部门仍需要的父级关系。
            parent_ids = self._parse_parent_path(parent_path)
            all_user_deps = list(self.department_users.find({}))
            user_dep_ids = {
                item.get("depId")
                for item in all_user_deps
                if item.get("userId") == request.userId and item.get("depId") != request.depId
            }

            if not user_dep_ids:
                for parent_id in parent_ids:
                    parent_dep_user = self.department_users.find_one({"depId": parent_id, "userId": request.userId})
                    if parent_dep_user:
                        self.department_users.delete_one({"_id": parent_dep_user.get("_id")})
            else:
                all_deps = {as_str_id(item.get("_id")): item for item in self.departments.find({})}
                parent_ids.reverse()

                for parent_id in parent_ids:
                    still_under_this_parent = False
                    for user_dep_id in list(user_dep_ids):
                        if user_dep_id == parent_id:
                            continue

                        user_dep = all_deps.get(user_dep_id)
                        if not user_dep:
                            continue

                        parent_path_value = user_dep.get("parentPath") or ""
                        if parent_id in parent_path_value or parent_id == user_dep.get("parentId"):
                            still_under_this_parent = True
                            break

                    if not still_under_this_parent:
                        parent_dep_user = self.department_users.find_one({"depId": parent_id, "userId": request.userId})
                        if parent_dep_user:
                            self.department_users.delete_one({"_id": parent_dep_user.get("_id")})
                            user_dep_ids.discard(parent_id)

    def department_user_info(self, user_id: str) -> DepartmentResponse:
        dep_users = list(self.department_users.find({"userId": user_id}))
        if not dep_users:
            raise BusinessException("user not linked to department")

        department = self.departments.find_one({"_id": {"$in": id_candidates(dep_users[0].get("depId"))}})
        if not department:
            raise BusinessException("department does not exist")

        parent_path = department.get("parentPath")
        if not parent_path:
            return self._build_department_response(department)

        parent_ids = self._parse_parent_path(parent_path)
        parent_deps = {
            as_str_id(item.get("_id")): item
            for item in self.departments.find({"_id": {"$in": id_in_candidates(parent_ids)}})
        }

        root: DepartmentResponse | None = None
        node: DepartmentResponse | None = None

        for dep_id in parent_ids:
            dep = parent_deps.get(dep_id)
            if not dep:
                continue

            if root is None:
                root = self._build_department_response(dep)
                node = root
                continue

            tmp = self._build_department_response(dep)
            if node.child is None:
                node.child = []
            node.child.append(tmp)
            node = tmp

        if node is not None:
            if node.child is None:
                node.child = []
            node.child.append(self._build_department_response(department))

        if root is None:
            return self._build_department_response(department)
        return root

    def _build_tree(self, root_dep: list[DepartmentResponse], group_dep: dict[str, list[DepartmentResponse]]) -> None:
        for dep in root_dep:
            path = self._build_parent_path(dep.parentPath, dep.id)
            children = group_dep.get(path)
            if children:
                self._build_tree(children, group_dep)
                dep.child = children

    @staticmethod
    def _build_parent_path(parent_path: str | None, dep_id: str) -> str:
        if not parent_path:
            return f":{dep_id}"
        return f"{parent_path}:{dep_id}"

    @staticmethod
    def _parse_parent_path(parent_path: str | None) -> list[str]:
        if not parent_path:
            return []
        parts = parent_path.split(":")
        return [item for item in parts[1:] if item]

    @staticmethod
    def _build_department_response(department: dict) -> DepartmentResponse:
        return DepartmentResponse(
            id=as_str_id(department.get("_id")),
            name=department.get("name", ""),
            parentId=department.get("parentId"),
            parentPath=department.get("parentPath"),
            level=department.get("level"),
            leaderId=department.get("leaderId"),
            count=department.get("count"),
        )
