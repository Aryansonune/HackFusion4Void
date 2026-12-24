"""Durable SQLAlchemy-backed LangGraph BaseCheckpointSaver for SQLite & PostgreSQL."""

import base64
from collections.abc import Callable, Iterator, Sequence
from typing import Any

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import (
    BaseCheckpointSaver,
    ChannelVersions,
    Checkpoint,
    CheckpointMetadata,
    CheckpointTuple,
    get_checkpoint_id,
)
from sqlalchemy import delete, desc, select
from sqlalchemy.orm import Session

from app.db.types import utc_now
from app.models.workflow import WorkflowCheckpoint


class DatabaseCheckpointSaver(BaseCheckpointSaver[str]):
    """Persists LangGraph checkpoints and pending writes in `workflow_checkpoints`."""

    def __init__(self, session_factory: Callable[[], Session]) -> None:
        super().__init__()
        self._session_factory = session_factory

    def _encode_typed(self, value: Any) -> tuple[str, str]:
        type_tag, raw_bytes = self.serde.dumps_typed(value)
        return type_tag, base64.b64encode(raw_bytes).decode("ascii")

    def _decode_typed(self, type_tag: str, payload_b64: str) -> Any:
        raw_bytes = base64.b64decode(payload_b64.encode("ascii"))
        return self.serde.loads_typed((type_tag, raw_bytes))

    def _row_to_tuple(self, row: WorkflowCheckpoint) -> CheckpointTuple:
        checkpoint = self._decode_typed(row.checkpoint_type or "json", row.checkpoint_payload)
        pending_writes = []
        for item in row.writes_json or []:
            task_id, channel, val_type, val_b64 = item
            pending_writes.append((task_id, channel, self._decode_typed(val_type, val_b64)))

        cfg: RunnableConfig = {
            "configurable": {
                "thread_id": row.thread_id,
                "checkpoint_ns": row.checkpoint_ns,
                "checkpoint_id": row.checkpoint_id,
            }
        }
        parent_cfg: RunnableConfig | None = None
        if row.parent_checkpoint_id:
            parent_cfg = {
                "configurable": {
                    "thread_id": row.thread_id,
                    "checkpoint_ns": row.checkpoint_ns,
                    "checkpoint_id": row.parent_checkpoint_id,
                }
            }
        return CheckpointTuple(
            config=cfg,
            checkpoint=checkpoint,
            metadata=dict(row.metadata_json or {}),
            parent_config=parent_cfg,
            pending_writes=pending_writes,
        )

    def get_tuple(self, config: RunnableConfig) -> CheckpointTuple | None:
        configurable = config.get("configurable", {})
        thread_id = str(configurable["thread_id"])
        checkpoint_ns = str(configurable.get("checkpoint_ns", ""))
        checkpoint_id = get_checkpoint_id(config)

        with self._session_factory() as db:
            stmt = select(WorkflowCheckpoint).where(
                WorkflowCheckpoint.thread_id == thread_id,
                WorkflowCheckpoint.checkpoint_ns == checkpoint_ns,
            )
            if checkpoint_id:
                stmt = stmt.where(WorkflowCheckpoint.checkpoint_id == checkpoint_id)
            else:
                stmt = stmt.order_by(
                    desc(WorkflowCheckpoint.created_at),
                    desc(WorkflowCheckpoint.checkpoint_id),
                ).limit(1)
            row = db.execute(stmt).scalar_one_or_none()
            if row is None:
                return None
            return self._row_to_tuple(row)

    def list(
        self,
        config: RunnableConfig | None,
        *,
        filter: dict[str, Any] | None = None,
        before: RunnableConfig | None = None,
        limit: int | None = None,
    ) -> Iterator[CheckpointTuple]:
        with self._session_factory() as db:
            stmt = select(WorkflowCheckpoint)
            if config:
                configurable = config.get("configurable", {})
                if "thread_id" in configurable:
                    stmt = stmt.where(
                        WorkflowCheckpoint.thread_id == str(configurable["thread_id"])
                    )
                if "checkpoint_ns" in configurable:
                    stmt = stmt.where(
                        WorkflowCheckpoint.checkpoint_ns == str(configurable["checkpoint_ns"])
                    )
            if before:
                before_id = get_checkpoint_id(before)
                if before_id:
                    stmt = stmt.where(WorkflowCheckpoint.checkpoint_id < before_id)
            stmt = stmt.order_by(
                desc(WorkflowCheckpoint.created_at),
                desc(WorkflowCheckpoint.checkpoint_id),
            )
            if limit is not None:
                stmt = stmt.limit(limit)

            rows = list(db.execute(stmt).scalars().all())
            for row in rows:
                meta = row.metadata_json or {}
                if filter and any(meta.get(k) != v for k, v in filter.items()):
                    continue
                yield self._row_to_tuple(row)

    def put(
        self,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> RunnableConfig:
        del new_versions
        configurable = config.get("configurable", {})
        thread_id = str(configurable["thread_id"])
        checkpoint_ns = str(configurable.get("checkpoint_ns", ""))
        parent_checkpoint_id = configurable.get("checkpoint_id")
        checkpoint_id = str(checkpoint["id"])
        type_tag, payload_b64 = self._encode_typed(checkpoint)

        with self._session_factory() as db:
            existing = db.get(
                WorkflowCheckpoint,
                (thread_id, checkpoint_ns, checkpoint_id),
            )
            if existing is None:
                row = WorkflowCheckpoint(
                    thread_id=thread_id,
                    checkpoint_ns=checkpoint_ns,
                    checkpoint_id=checkpoint_id,
                    parent_checkpoint_id=str(parent_checkpoint_id) if parent_checkpoint_id else None,
                    checkpoint_type=type_tag,
                    checkpoint_payload=payload_b64,
                    metadata_json=dict(metadata or {}),
                    writes_json=[],
                    created_at=utc_now(),
                )
                db.add(row)
            else:
                existing.checkpoint_type = type_tag
                existing.checkpoint_payload = payload_b64
                existing.metadata_json = dict(metadata or {})
            db.commit()

        return {
            "configurable": {
                "thread_id": thread_id,
                "checkpoint_ns": checkpoint_ns,
                "checkpoint_id": checkpoint_id,
            }
        }

    def put_writes(
        self,
        config: RunnableConfig,
        writes: Sequence[tuple[str, Any]],
        task_id: str,
        task_path: str = "",
    ) -> None:
        del task_path
        configurable = config.get("configurable", {})
        thread_id = str(configurable["thread_id"])
        checkpoint_ns = str(configurable.get("checkpoint_ns", ""))
        checkpoint_id = str(configurable["checkpoint_id"])

        with self._session_factory() as db:
            row = db.get(WorkflowCheckpoint, (thread_id, checkpoint_ns, checkpoint_id))
            if row is None:
                return
            current_writes = list(row.writes_json or [])
            for channel, value in writes:
                val_type, val_b64 = self._encode_typed(value)
                current_writes.append([task_id, channel, val_type, val_b64])
            row.writes_json = current_writes
            db.commit()

    def delete_thread(self, thread_id: str) -> None:
        with self._session_factory() as db:
            db.execute(
                delete(WorkflowCheckpoint).where(WorkflowCheckpoint.thread_id == str(thread_id))
            )
            db.commit()
