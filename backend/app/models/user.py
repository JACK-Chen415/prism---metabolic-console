"""
用户数据模型
"""

from datetime import datetime
from typing import Optional
from sqlalchemy import String, Boolean, Text, Enum as SQLEnum
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.sql import false
import enum

from app.core.database import Base, UTCDateTime, database_timestamp


class Gender(str, enum.Enum):
    """性别枚举"""
    MALE = "MALE"
    FEMALE = "FEMALE"


class User(Base):
    """用户表"""
    
    __tablename__ = "users"
    
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    
    # 认证信息
    phone: Mapped[str] = mapped_column(String(20), unique=True, index=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    
    # 基本信息
    nickname: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    avatar_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    
    # 身体参数
    gender: Mapped[Optional[Gender]] = mapped_column(SQLEnum(Gender), nullable=True)
    age: Mapped[Optional[int]] = mapped_column(nullable=True)
    height: Mapped[Optional[float]] = mapped_column(nullable=True)  # cm
    weight: Mapped[Optional[float]] = mapped_column(nullable=True)  # kg
    
    # 账户状态
    is_admin: Mapped[bool] = mapped_column(Boolean, server_default=false(), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    is_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    
    # 时间戳
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        server_default=database_timestamp
    )
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        server_default=database_timestamp,
        onupdate=database_timestamp
    )
    last_login_at: Mapped[Optional[datetime]] = mapped_column(
        UTCDateTime(),
        nullable=True
    )
    
    # 关系
    meals: Mapped[list["Meal"]] = relationship(
        "Meal",
        back_populates="user",
        cascade="all, delete-orphan"
    )
    conditions: Mapped[list["HealthCondition"]] = relationship(
        "HealthCondition",
        back_populates="user",
        cascade="all, delete-orphan"
    )
    messages: Mapped[list["AppMessage"]] = relationship(
        "AppMessage",
        back_populates="user",
        cascade="all, delete-orphan"
    )
    chat_sessions: Mapped[list["ChatSession"]] = relationship(
        "ChatSession",
        back_populates="user",
        cascade="all, delete-orphan"
    )
    knowledge_audit_logs: Mapped[list["KnowledgeAuditLog"]] = relationship(
        "KnowledgeAuditLog",
        back_populates="user",
        cascade="save-update, merge"
    )


# 导入关联模型以避免循环导入问题
from app.models.meal import Meal
from app.models.health_condition import HealthCondition
from app.models.message import AppMessage
from app.models.chat import ChatSession
