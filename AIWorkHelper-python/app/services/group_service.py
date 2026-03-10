from __future__ import annotations

import time

from pymongo.database import Database

from app.database import new_id


class GroupService:
    def __init__(self, db: Database) -> None:
        self.group_members = db["group_member"]

    def get_group_member_ids(self, group_id: str) -> list[str]:
        members = list(self.group_members.find({"groupId": group_id}))
        return [item.get("userId") for item in members]

    def add_member(self, group_id: str, user_id: str) -> None:
        # 幂等处理：已在群里则直接返回，避免重复写入。
        if self.group_members.find_one({"groupId": group_id, "userId": user_id}):
            return

        now = int(time.time())
        self.group_members.insert_one(
            {
                "_id": new_id(),
                "groupId": group_id,
                "userId": user_id,
                "createAt": now,
                "updateAt": now,
            }
        )

    def remove_member(self, group_id: str, user_id: str) -> None:
        self.group_members.delete_one({"groupId": group_id, "userId": user_id})

    def is_member(self, group_id: str, user_id: str) -> bool:
        return self.group_members.find_one({"groupId": group_id, "userId": user_id}) is not None

    def get_member_count(self, group_id: str) -> int:
        return self.group_members.count_documents({"groupId": group_id})

    def add_members(self, group_id: str, user_ids: list[str]) -> None:
        for user_id in user_ids:
            self.add_member(group_id, user_id)
