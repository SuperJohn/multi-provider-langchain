from __future__ import annotations

import base64
import binascii
import os
from pathlib import Path
from threading import Lock
from typing import List, Optional
from uuid import uuid4

import orjson

from .schemas import ConversationRecord, ConversationSummary, MessageRecord


class ConversationStore:
    """Filesystem-backed conversation store with simple locking."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)
        self._lock = Lock()

    def _conversation_dir(self, conversation_id: str) -> Path:
        return self.root / conversation_id

    def _conversation_path(self, conversation_id: str) -> Path:
        return self._conversation_dir(conversation_id) / "conversation.json"

    def create(self, provider: str, model: str, metadata: Optional[dict] = None) -> ConversationRecord:
        conversation_id = uuid4().hex
        record = ConversationRecord(
            id=conversation_id,
            provider=provider,
            model=model,
            created_at=self._now(),
            updated_at=self._now(),
            metadata=metadata or {},
        )
        self._write_record(record)
        return record

    def get(self, conversation_id: str) -> Optional[ConversationRecord]:
        path = self._conversation_path(conversation_id)
        if not path.exists():
            return None
        with path.open("rb") as fh:
            data = orjson.loads(fh.read())
        return ConversationRecord.model_validate(data)

    def upsert_message(
        self,
        conversation_id: str,
        message: MessageRecord,
    ) -> ConversationRecord:
        with self._lock:
            record = self.get(conversation_id)
            if record is None:
                raise FileNotFoundError(f"Conversation {conversation_id} not found")
            record.messages.append(message)
            record.updated_at = self._now()
            self._write_record(record)
            return record

    def update_summary(self, conversation_id: str, summary: Optional[str]) -> ConversationRecord:
        with self._lock:
            record = self.get(conversation_id)
            if record is None:
                raise FileNotFoundError(f"Conversation {conversation_id} not found")
            record.summary = summary
            record.updated_at = self._now()
            self._write_record(record)
            return record

    def touch_metadata(self, conversation_id: str, metadata: dict) -> ConversationRecord:
        with self._lock:
            record = self.get(conversation_id)
            if record is None:
                raise FileNotFoundError(f"Conversation {conversation_id} not found")
            record.metadata.update(metadata)
            record.updated_at = self._now()
            self._write_record(record)
            return record

    def list_conversations(self) -> List[ConversationSummary]:
        summaries: List[ConversationSummary] = []
        for path in self.root.glob("*/conversation.json"):
            with path.open("rb") as fh:
                data = orjson.loads(fh.read())
            record = ConversationRecord.model_validate(data)
            summaries.append(
                ConversationSummary(
                    id=record.id,
                    provider=record.provider,
                    model=record.model,
                    created_at=record.created_at,
                    updated_at=record.updated_at,
                    message_count=len(record.messages),
                    summary_preview=(record.summary[:160] + "…") if record.summary else None,
                )
            )
        summaries.sort(key=lambda item: item.updated_at, reverse=True)
        return summaries

    def ensure_assets_dir(self, conversation_id: str) -> Path:
        assets_dir = self._conversation_dir(conversation_id) / "assets"
        assets_dir.mkdir(parents=True, exist_ok=True)
        return assets_dir

    def save_canvas_image(self, conversation_id: str, image_base64: str) -> Path:
        assets_dir = self.ensure_assets_dir(conversation_id)
        payload = image_base64.split(",", 1)[-1]
        try:
            image_bytes = base64.b64decode(payload)
        except (ValueError, binascii.Error) as exc:
            raise ValueError("Invalid base64 image payload.") from exc
        filename = f"{uuid4().hex}.png"
        image_path = assets_dir / filename
        with image_path.open("wb") as fh:
            fh.write(image_bytes)
        return image_path

    def save_audio_asset(
        self,
        conversation_id: str,
        audio_bytes: bytes,
        *,
        content_type: str,
    ) -> Path:
        assets_dir = self.ensure_assets_dir(conversation_id)
        suffix = {
            "audio/mpeg": ".mp3",
            "audio/mp3": ".mp3",
            "audio/wav": ".wav",
            "audio/x-wav": ".wav",
            "audio/webm": ".webm",
            "audio/ogg": ".ogg",
        }.get(content_type, ".bin")
        filename = f"{uuid4().hex}{suffix}"
        audio_path = assets_dir / filename
        with audio_path.open("wb") as fh:
            fh.write(audio_bytes)
        return audio_path

    def _write_record(self, record: ConversationRecord) -> None:
        conv_dir = self._conversation_dir(record.id)
        conv_dir.mkdir(parents=True, exist_ok=True)
        path = conv_dir / "conversation.json"
        payload = record.model_dump(mode="json")
        with path.open("wb") as fh:
            fh.write(orjson.dumps(payload, option=orjson.OPT_INDENT_2))

    @staticmethod
    def _now():
        from datetime import datetime

        return datetime.utcnow()


def ensure_permissions(path: Path) -> None:
    """Ensure conversation directories are not world-readable."""
    current_mode = path.stat().st_mode if path.exists() else None
    path.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path, 0o700)
    except PermissionError:
        # Best-effort on platforms that respect permissions.
        pass
    if current_mode and current_mode != path.stat().st_mode:
        pass
