# repair_db_skill.py
import os
import uuid
from datetime import datetime
from typing import Any, Dict, Optional, Tuple

from sqlalchemy import (
    create_engine,
    String,
    DateTime,
    Integer,
    ForeignKey,
    Index,
    Text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, Session


class Base(DeclarativeBase):
    pass


class Vehicle(Base):
    __tablename__ = "vehicles"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    vin: Mapped[Optional[str]] = mapped_column(String(32), nullable=True, unique=True)
    plate: Mapped[Optional[str]] = mapped_column(String(32), nullable=True, index=True)
    model: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)

    events: Mapped[list["RepairEvent"]] = relationship(back_populates="vehicle")


class RepairEvent(Base):
    __tablename__ = "repair_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    vehicle_id: Mapped[str] = mapped_column(String(36), ForeignKey("vehicles.id"), nullable=False, index=True)

    event_time: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    odometer_km: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)

    # v0 demo：工项列表 & 总费用（分）
    work_items: Mapped[Any] = mapped_column(JSONB, nullable=False, default=list)
    total_cost_cents: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)

    # 成功那次的原文、结构化结果、meta（你说不保存失败尝试，所以只存最终成功）
    raw_text: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    extracted_json: Mapped[Any] = mapped_column(JSONB, nullable=False, default=dict)
    meta: Mapped[Any] = mapped_column(JSONB, nullable=False, default=dict)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)

    vehicle: Mapped["Vehicle"] = relationship(back_populates="events")


Index("ix_repair_events_vehicle_time", RepairEvent.vehicle_id, RepairEvent.event_time.desc())
Index("ix_repair_events_vehicle_odo", RepairEvent.vehicle_id, RepairEvent.odometer_km.desc())


def init_db(database_url: Optional[str] = None):
    """Demo：create_all。生产建议改 Alembic 迁移。"""
    url = database_url or os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError("DATABASE_URL is not set.")

    engine = create_engine(url, pool_pre_ping=True)
    Base.metadata.create_all(engine)
    return engine


def _pick_vehicle_keys(record: Dict[str, Any]) -> Tuple[Optional[str], Optional[str], Optional[str]]:
    vin = record.get("vin") or record.get("vehicle", {}).get("vin")
    plate = record.get("plate") or record.get("vehicle", {}).get("plate")
    model = record.get("car_model") or record.get("vehicle", {}).get("model")
    return vin, plate, model


def _normalize_total_cost_cents(record: Dict[str, Any]) -> Optional[int]:
    # 你要求数据库存“分”
    if record.get("total_cost_cents") is not None:
        return int(record["total_cost_cents"])
    if record.get("total_cost") is not None:
        # 假设 total_cost 是“元”的整数
        return int(record["total_cost"]) * 100
    return None


def save_repair_event(
    record: Dict[str, Any],
    *,
    engine=None,
    raw_text: Optional[str] = None,
    event_time: Optional[datetime] = None,
) -> Dict[str, str]:
    """
    只用于写入“verifier 通过”的结果。
    返回:vehicle_id, event_id
    """
    if engine is None:
        engine = init_db()

    vin, plate, model = _pick_vehicle_keys(record)
    if not vin and not plate:
        raise ValueError("record must contain at least vin or plate.")

    odometer_km = record.get("mileage_km")
    if odometer_km is not None:
        odometer_km = int(odometer_km)

    work_items = record.get("work_items") or []
    if not isinstance(work_items, list):
        raise ValueError("work_items must be a list.")

    total_cost_cents = _normalize_total_cost_cents(record)

    extracted_json = record
    meta = record.get("meta") or {}

    with Session(engine) as session:
        vehicle = None

        # VIN 优先
        if vin:
            vehicle = session.query(Vehicle).filter(Vehicle.vin == vin).one_or_none()

        # 无 VIN 时用 plate（demo 简化）
        if vehicle is None and (not vin) and plate:
            vehicle = session.query(Vehicle).filter(Vehicle.plate == plate).one_or_none()

        if vehicle is None:
            vehicle = Vehicle(vin=vin, plate=plate, model=model)
            session.add(vehicle)
        else:
            if not vehicle.vin and vin:
                vehicle.vin = vin
            if not vehicle.plate and plate:
                vehicle.plate = plate
            if not vehicle.model and model:
                vehicle.model = model
            vehicle.updated_at = datetime.utcnow()

        session.flush()

        event = RepairEvent(
            vehicle_id=vehicle.id,
            event_time=event_time,
            odometer_km=odometer_km,
            work_items=work_items,
            total_cost_cents=total_cost_cents,
            raw_text=raw_text,
            extracted_json=extracted_json,
            meta=meta,
        )
        session.add(event)
        session.commit()

        return {"vehicle_id": vehicle.id, "event_id": event.id}


def get_vehicle_timeline(
    *,
    vin: Optional[str] = None,
    plate: Optional[str] = None,
    limit: int = 50,
    engine=None,
):
    """
    获取某辆车的维修时间轴（按时间倒序）

    返回：
    [
      {
        "event_id": ...,
        "event_time": ...,
        "odometer_km": ...,
        "work_items": [...],
        "total_cost_cents": ...,
        "created_at": ...
      },
      ...
    ]
    """

    if not vin and not plate:
        raise ValueError("vin or plate is required.")

    if engine is None:
        engine = init_db()

    with Session(engine) as session:

        q = session.query(Vehicle)

        if vin:
            q = q.filter(Vehicle.vin == vin)
        else:
            q = q.filter(Vehicle.plate == plate)

        vehicle = q.one_or_none()

        if not vehicle:
            return []

        events = (
            session.query(RepairEvent)
            .filter(RepairEvent.vehicle_id == vehicle.id)
            .order_by(
                RepairEvent.event_time.desc().nullslast(),
                RepairEvent.created_at.desc(),
            )
            .limit(limit)
            .all()
        )

        result = []

        for e in events:
            result.append({
                "event_id": e.id,
                "event_time": e.event_time,
                "odometer_km": e.odometer_km,
                "work_items": e.work_items,
                "total_cost_cents": e.total_cost_cents,
                "created_at": e.created_at,
            })

        return result


def get_vehicle_summary(
    *,
    vin: Optional[str] = None,
    plate: Optional[str] = None,
    days: int = 180,
    engine=None,
):
    """
    获取：
    - 最近一次维修
    - 最近 N 天总花费（分）
    """

    if not vin and not plate:
        raise ValueError("vin or plate is required.")

    if engine is None:
        engine = init_db()

    from datetime import timedelta

    with Session(engine) as session:

        q = session.query(Vehicle)

        if vin:
            q = q.filter(Vehicle.vin == vin)
        else:
            q = q.filter(Vehicle.plate == plate)

        vehicle = q.one_or_none()

        if not vehicle:
            return None

        # 最近一次维修
        last_event = (
            session.query(RepairEvent)
            .filter(RepairEvent.vehicle_id == vehicle.id)
            .order_by(
                RepairEvent.event_time.desc().nullslast(),
                RepairEvent.created_at.desc(),
            )
            .first()
        )

        # 最近 N 天
        cutoff = datetime.utcnow() - timedelta(days=days)

        recent_events = (
            session.query(RepairEvent)
            .filter(
                RepairEvent.vehicle_id == vehicle.id,
                RepairEvent.created_at >= cutoff,
            )
            .all()
        )

        total_cost = 0

        for e in recent_events:
            if e.total_cost_cents:
                total_cost += e.total_cost_cents

        return {
            "vehicle_id": vehicle.id,
            "vin": vehicle.vin,
            "plate": vehicle.plate,
            "model": vehicle.model,

            "last_event": {
                "event_id": last_event.id if last_event else None,
                "event_time": last_event.event_time if last_event else None,
                "odometer_km": last_event.odometer_km if last_event else None,
                "work_items": last_event.work_items if last_event else None,
                "total_cost_cents": last_event.total_cost_cents if last_event else None,
            } if last_event else None,

            "recent_days": days,
            "recent_total_cost_cents": total_cost,
            "recent_event_count": len(recent_events),
        }
