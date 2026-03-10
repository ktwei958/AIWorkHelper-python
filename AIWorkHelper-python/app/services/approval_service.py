from __future__ import annotations

import random
import time
from datetime import datetime

from pymongo import DESCENDING
from pymongo.database import Database

from app.database import as_str_id, id_candidates, id_in_candidates
from app.exceptions import BusinessException
from app.models import (
    ApprovalListItemResponse,
    ApprovalListRequest,
    ApprovalListResponse,
    ApprovalOptionType,
    ApprovalRequest,
    ApprovalResponse,
    ApprovalStatus,
    ApprovalType,
    Approver,
    DisposeRequest,
    LeaveType,
    TimeFormatType,
)


class ApprovalService:
    def __init__(self, db: Database) -> None:
        self.db = db
        self.approvals = db["approval"]
        self.users = db["user"]
        self.departments = db["department"]
        self.department_users = db["department_user"]

    def info(self, approval_id: str) -> ApprovalResponse:
        approval = self.approvals.find_one({"_id": {"$in": id_candidates(approval_id)}})
        if not approval:
            raise BusinessException("approval does not exist")

        participants = list(approval.get("participation", []) or [])
        users = {
            as_str_id(u.get("_id")): u
            for u in self.users.find({"_id": {"$in": id_in_candidates(participants)}})
        }

        applicant = users.get(approval.get("userId"))
        if not applicant:
            raise BusinessException("applicant does not exist")

        user_info = Approver(userId=as_str_id(applicant.get("_id")), userName=applicant.get("name"))

        current_approver = users.get(approval.get("approvalId"))
        approver_info = Approver(
            userId=as_str_id(current_approver.get("_id")) if current_approver else None,
            userName=current_approver.get("name") if current_approver else None,
        )

        approvers: list[Approver] = []
        for item in approval.get("approvers", []) or []:
            user = users.get(item.get("userId"))
            approvers.append(
                Approver(
                    userId=item.get("userId"),
                    userName=user.get("name", "") if user else "",
                    status=item.get("status"),
                    reason=item.get("reason"),
                )
            )

        copy_persons: list[Approver] = []
        for item in approval.get("copyPersons", []) or []:
            user = users.get(item.get("userId"))
            copy_persons.append(
                Approver(
                    userId=item.get("userId"),
                    userName=user.get("name", "") if user else "",
                    status=item.get("status"),
                    reason=item.get("reason"),
                )
            )

        return ApprovalResponse(
            id=as_str_id(approval.get("_id")),
            user=user_info,
            no=approval.get("no"),
            type=approval.get("type"),
            status=approval.get("status"),
            title=approval.get("title"),
            abstract_=approval.get("abstract"),
            reason=approval.get("reason"),
            approver=approver_info,
            approvers=approvers,
            copyPersons=copy_persons,
            finishAt=approval.get("finishAt"),
            finishDay=approval.get("finishDay"),
            finishMonth=approval.get("finishMonth"),
            finishYeas=approval.get("finishYeas"),
            makeCard=approval.get("makeCard"),
            leave=approval.get("leave"),
            goOut=approval.get("goOut"),
            updateAt=approval.get("updateAt"),
            createAt=approval.get("createAt"),
        )

    def create(self, request: ApprovalRequest, current_user_id: str) -> str:
        if not current_user_id:
            raise BusinessException("user not logged in")

        user = self.users.find_one({"_id": {"$in": id_candidates(current_user_id)}})
        if not user:
            raise BusinessException("user does not exist")

        now = int(time.time())
        approval: dict = {
            "_id": self._new_id(),
            "userId": current_user_id,
            "no": self._generate_random_no(11),
            "type": request.type,
            "status": ApprovalStatus.PROCESSED,
            "reason": request.reason,
            "createAt": now,
            "updateAt": now,
        }

        # 根据审批类型填充具体业务字段（请假/补卡/外出等）。
        abstract_text = self._process_approval_content(approval, request)
        approval["title"] = f"{user.get('name', '')} submitted {self._approval_type_name(request.type)}"
        approval["abstract"] = abstract_text

        self._build_approval_process(approval, current_user_id)

        self.approvals.insert_one(approval)
        return approval["_id"]

    def dispose(self, request: DisposeRequest, current_user_id: str) -> None:
        if not current_user_id:
            raise BusinessException("user not logged in")

        approval = self.approvals.find_one({"_id": {"$in": id_candidates(request.approvalId)}})
        if not approval:
            raise BusinessException("approval does not exist")

        if request.status == ApprovalStatus.CANCEL:
            # 取消只能由发起人执行。
            if current_user_id != approval.get("userId"):
                raise BusinessException("only applicant can cancel")
            self.approvals.update_one(
                {"_id": approval.get("_id")},
                {"$set": {"status": ApprovalStatus.CANCEL, "updateAt": int(time.time())}},
            )
            return

        if current_user_id != approval.get("approvalId"):
            # 审批操作只能由当前轮到的审批人执行。
            raise BusinessException("you are not current approver")

        if approval.get("status") == ApprovalStatus.CANCEL:
            raise BusinessException("approval already canceled")
        if approval.get("status") == ApprovalStatus.PASS:
            raise BusinessException("approval already passed")
        if approval.get("status") == ApprovalStatus.REFUSE:
            raise BusinessException("approval already refused")

        approvers = approval.get("approvers", []) or []
        approval_idx = approval.get("approvalIdx", 0)

        if request.status == ApprovalStatus.REFUSE:
            if 0 <= approval_idx < len(approvers):
                approvers[approval_idx]["status"] = ApprovalStatus.REFUSE
                approvers[approval_idx]["reason"] = request.reason
            approval["status"] = ApprovalStatus.REFUSE

        elif request.status == ApprovalStatus.PASS:
            if 0 <= approval_idx < len(approvers):
                approvers[approval_idx]["status"] = ApprovalStatus.PASS
                approvers[approval_idx]["reason"] = request.reason

                if len(approvers) - 1 > approval_idx:
                    # 当前审批人通过后，流转到下一位审批人。
                    approval_idx += 1
                    approval["approvalIdx"] = approval_idx
                    approval["approvalId"] = approvers[approval_idx].get("userId")
                else:
                    is_pass = all(item.get("status") == ApprovalStatus.PASS for item in approvers)
                    if is_pass:
                        approval["status"] = ApprovalStatus.PASS

        approval["approvers"] = approvers
        approval["updateAt"] = int(time.time())
        self.approvals.update_one({"_id": approval.get("_id")}, {"$set": approval})

    def list(self, request: ApprovalListRequest, current_user_id: str) -> ApprovalListResponse:
        if not current_user_id:
            raise BusinessException("user not logged in")

        page = max(1, request.page or 1)
        page_size = max(1, request.count or 10)

        query: dict
        if request.type == ApprovalOptionType.SUBMIT:
            query = {"userId": current_user_id}
        elif request.type == ApprovalOptionType.AUDIT:
            query = {"approvalId": current_user_id, "status": ApprovalStatus.PROCESSED}
        else:
            query = {"participation": current_user_id}

        cursor = self.approvals.find(query).sort("createAt", DESCENDING).skip((page - 1) * page_size).limit(page_size)
        approvals = list(cursor)
        count = self.approvals.count_documents(query)

        data = [
            ApprovalListItemResponse(
                id=as_str_id(item.get("_id")),
                no=item.get("no"),
                type=item.get("type"),
                status=item.get("status"),
                title=item.get("title"),
                abstract_=item.get("abstract"),
                createId=item.get("userId"),
                participatingId=item.get("approvalId"),
                createAt=item.get("createAt"),
                leave=item.get("leave"),
                makeCard=item.get("makeCard"),
                goOut=item.get("goOut"),
            )
            for item in approvals
        ]

        return ApprovalListResponse(count=count, data=data)

    def _process_approval_content(self, approval: dict, request: ApprovalRequest) -> str:
        abstract_text = ""

        if request.type == ApprovalType.LEAVE and request.leave:
            leave = request.leave.model_dump(by_alias=True)
            start_time = leave.get("startTime") or 0
            end_time = leave.get("endTime") or 0
            if leave.get("timeType") == TimeFormatType.HOUR:
                duration = (end_time - start_time) / 3600.0
            else:
                duration = (end_time - start_time) / 86400.0
            leave["duration"] = duration
            approval["leave"] = leave
            approval["reason"] = leave.get("reason")
            leave_type_name = self._leave_type_name(leave.get("type"))
            abstract_text = f"[{leave_type_name}] [{self._format_timestamp(start_time)}]-[{self._format_timestamp(end_time)}]"

        elif request.type == ApprovalType.GO_OUT and request.goOut:
            go_out = request.goOut.model_dump(by_alias=True)
            start_time = go_out.get("startTime") or 0
            end_time = go_out.get("endTime") or 0
            go_out["duration"] = (end_time - start_time) / 3600.0
            approval["goOut"] = go_out
            approval["reason"] = go_out.get("reason")
            abstract_text = f"[{self._format_timestamp(start_time)}]-[{self._format_timestamp(end_time)}]"

        elif request.type == ApprovalType.MAKE_CARD and request.makeCard:
            make_card = request.makeCard.model_dump(by_alias=True)
            approval["makeCard"] = make_card
            approval["reason"] = make_card.get("reason")
            abstract_text = f"[{self._format_timestamp(make_card.get('date'))}] [{make_card.get('reason')}]"

        else:
            approval["reason"] = request.reason
            abstract_text = request.abstract_ or ""

        return abstract_text

    def _build_approval_process(self, approval: dict, user_id: str) -> None:
        # 审批链路按“当前部门负责人 -> 上级部门负责人”逐级构建。
        dep_users = list(self.department_users.find({"userId": user_id}))
        if not dep_users:
            raise BusinessException("user not assigned to any department")

        user_dep_ids = [item.get("depId") for item in dep_users]
        user_deps = list(self.departments.find({"_id": {"$in": id_in_candidates(user_dep_ids)}}))
        if not user_deps:
            raise BusinessException("user departments do not exist")

        department = max(user_deps, key=lambda item: len(item.get("parentPath") or ""))
        parent_ids = self._parse_parent_path_approval(department.get("parentPath"))
        parent_deps = {
            as_str_id(item.get("_id")): item
            for item in self.departments.find({"_id": {"$in": id_in_candidates(parent_ids)}})
        }

        approvers: list[dict] = []
        participations: list[str] = []

        approvers.append({"userId": department.get("leaderId"), "status": ApprovalStatus.PROCESSED})
        participations.append(department.get("leaderId"))
        participations.append(user_id)

        for i in range(len(parent_ids) - 1, 0, -1):
            parent_id = parent_ids[i]
            parent_dep = parent_deps.get(parent_id)
            if parent_dep:
                approvers.append({"userId": parent_dep.get("leaderId"), "status": ApprovalStatus.NOT_STARTED})
                participations.append(parent_dep.get("leaderId"))

        approval["approvers"] = approvers
        approval["participation"] = participations
        approval["approvalId"] = department.get("leaderId")
        approval["approvalIdx"] = 0

    @staticmethod
    def _format_timestamp(timestamp: int | None) -> str:
        if not timestamp:
            return "not set"
        return datetime.fromtimestamp(int(timestamp)).strftime("%Y-%m-%d %H:%M")

    @staticmethod
    def _generate_random_no(width: int) -> str:
        return "".join(str(random.randint(0, 9)) for _ in range(width))

    @staticmethod
    def _parse_parent_path_approval(parent_path: str | None) -> list[str]:
        if not parent_path:
            return []
        return [item for item in parent_path.split(":") if item]

    @staticmethod
    def _approval_type_name(value: int | None) -> str:
        mapping = {
            ApprovalType.UNIVERSAL: "universal approval",
            ApprovalType.LEAVE: "leave approval",
            ApprovalType.MAKE_CARD: "make-card approval",
            ApprovalType.GO_OUT: "go-out approval",
        }
        return mapping.get(value, "approval")

    @staticmethod
    def _leave_type_name(value: int | None) -> str:
        mapping = {
            LeaveType.MATTER: "personal leave",
            LeaveType.REST: "compensatory leave",
            LeaveType.FALL: "sick leave",
            LeaveType.ANNUAL: "annual leave",
            LeaveType.MATERNITY: "maternity leave",
            LeaveType.PATERNITY: "paternity leave",
            LeaveType.MARRIAGE: "marriage leave",
            LeaveType.FUNERAL: "funeral leave",
            LeaveType.BREASTFEEDING: "breastfeeding leave",
        }
        return mapping.get(value, "unknown")

    @staticmethod
    def _new_id() -> str:
        from app.database import new_id

        return new_id()
