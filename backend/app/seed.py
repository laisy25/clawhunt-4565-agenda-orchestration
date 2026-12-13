"""演示数据：一套虚构的三日活动，供本地运行、截图与集成用例复用。

代码只写虚构的人名与机构（全部为演示虚构，不含真实个人信息）。
"""
from __future__ import annotations

from datetime import date

from sqlalchemy.orm import Session

from . import models, services

EVENT_CODE = "EVT-DEMO-2026"
DAYS = [date(2026, 3, 2), date(2026, 3, 3), date(2026, 3, 4)]


def build_demo(db: Session, event_code: str = EVENT_CODE, timezone: str = "Asia/Shanghai") -> models.Event:
    ev = services.create_event(
        db,
        {
            "code": event_code,
            "name": "城市共创周 2026（演示）",
            "day_dates": DAYS,
            "timezone": timezone,
            "note": "演示数据，全部虚构",
            "feishu_table_id": "tbl_demo_agenda_2026",
        },
    )
    main_hall = services.create_area(
        db, ev, {"name": "主会场", "exclusive": True, "sort_order": 1, "location": "A 馆 1F"}
    )
    workshop = services.create_area(
        db, ev, {"name": "工作坊区", "exclusive": False, "sort_order": 2, "location": "A 馆 2F"}
    )
    services.create_area(
        db, ev, {"name": "展区", "exclusive": False, "sort_order": 3, "location": "中庭"}
    )

    zhang = services.create_guest(
        db,
        ev,
        {
            "display_name": "张岚",
            "job_title": "品牌总监",
            "organization": "云杉设计（虚构）",
            "photo_version": "2026-v3",
            "invite_status": "confirmed",
            "tags": ["演讲", "圆桌"],
            "is_public": True,
        },
    )
    chen = services.create_guest(
        db,
        ev,
        {
            "display_name": "陈砚",
            "job_title": "独立策展人",
            "organization": "拾光工作室（虚构）",
            "photo_version": "2026-v1",
            "invite_status": "invited",
            "tags": ["演讲", "对谈"],
            "is_public": True,
        },
    )
    zhou = services.create_guest(
        db,
        ev,
        {
            "display_name": "周珂",
            "job_title": "技术负责人",
            "organization": "开源硬件社（虚构）",
            "photo_version": "",
            "invite_status": "confirmed",
            "tags": ["工作坊"],
            "is_public": True,
        },
    )

    services.add_availability(
        db,
        ev,
        {
            "guest_id": zhang.id,
            "date": DAYS[0],
            "start": "09:00",
            "end": "12:00",
            "kind": "morning",
            "label": "只限上午",
        },
    )
    services.add_availability(
        db,
        ev,
        {
            "guest_id": zhang.id,
            "date": DAYS[1],
            "start": "14:00",
            "end": "18:00",
            "kind": "afternoon",
            "label": "下午两点左右到",
        },
    )
    services.add_availability(
        db,
        ev,
        {
            "guest_id": chen.id,
            "date": DAYS[2],
            "start": "13:00",
            "end": "15:30",
            "kind": "closing",
            "label": "压轴",
        },
    )
    services.add_availability(
        db,
        ev,
        {
            "guest_id": zhou.id,
            "date": DAYS[2],
            "start": "09:00",
            "end": "11:30",
            "kind": "morning",
            "label": "只限上午",
        },
    )

    sessions = [
        ("S-D1-01", DAYS[0], "09:00", "10:00", main_hall.id, "开场与主题演讲", "林洁", "策展组", [zhang.id]),
        ("S-D1-02", DAYS[0], "10:00", "11:30", main_hall.id, "圆桌：品牌共创", "林洁", "策展组", [zhang.id]),
        ("S-D1-03", DAYS[0], "13:30", "15:00", workshop.id, "设计工作坊", "周珂", "工作坊组", [zhou.id]),
        ("S-D2-01", DAYS[1], "09:00", "10:00", main_hall.id, "第二日开场", "林洁", "策展组", []),
        ("S-D2-02", DAYS[1], "14:00", "15:30", main_hall.id, "实作演示", "林洁", "工作坊组", [zhang.id]),
        ("S-D3-01", DAYS[2], "09:30", "11:00", workshop.id, "黑客松冲刺", "周珂", "工作坊组", [zhou.id]),
        ("S-D3-02", DAYS[2], "13:30", "15:00", main_hall.id, "闭幕与压轴对谈", "林洁", "策展组", [chen.id]),
    ]
    for code, day, start, end, area_id, topic, host, owner, guest_ids in sessions:
        services.create_session(
            db,
            ev,
            {
                "code": code,
                "date": day,
                "start": start,
                "end": end,
                "area_id": area_id,
                "topic": topic,
                "host_text": host,
                "owner": owner,
                "guest_ids": guest_ids,
                "prep_notes": "演示数据",
            },
        )
    return ev


def main() -> None:  # pragma: no cover - 本地一次性脚本
    from .db import Base, make_engine, make_session_factory

    engine = make_engine()
    Base.metadata.create_all(engine)
    factory = make_session_factory(engine)
    with factory() as db:
        ev = build_demo(db)
        db.commit()
        print(f"已建演示活动 {ev.code} / {ev.id}")


if __name__ == "__main__":  # pragma: no cover
    main()
