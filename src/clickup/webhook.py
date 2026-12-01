"""Signed webhook intake and event parsing. Receiver never touches the desktop."""
import hashlib
import hmac
import json
from datetime import datetime, timezone
from src.models import Transition, utcnow


def verify_signature(secret: str, body: bytes, supplied: str) -> bool:
    expected = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return bool(supplied) and hmac.compare_digest(expected, supplied.lower())


def parse_events(payload: dict, config):
    if str(payload.get("webhook_id")) != config.webhook_id:
        raise ValueError("unexpected webhook ID")
    task_id = str(payload.get("task_id") or "")
    if not task_id:
        raise ValueError("missing task ID")
    event = payload.get("event")
    if event not in {"taskStatusUpdated", "taskAssigneeUpdated", "taskDeleted", "taskUpdated", "taskTagUpdated"}:
        return []
    output = []
    items = payload.get("history_items") or []
    if event == "taskDeleted" and not items:
        items = [{"id": "delete:" + task_id, "field": "deleted", "date": None, "before": None, "after": True}]
    for item in items:
        key = f"{config.webhook_id}:{item['id']}"
        field = item.get("field")
        status_change = event == "taskStatusUpdated" and field == "status"
        tag_change = event == "taskTagUpdated" and field == "tag" and config.trigger_mode == "tag"
        archive_change = event == "taskUpdated" and field in {"archived", "archive"}
        if not (status_change or tag_change or archive_change or event in {"taskAssigneeUpdated", "taskDeleted"}):
            continue
        stamp = datetime.fromtimestamp(int(item["date"]) / 1000, timezone.utc).isoformat() if item.get("date") else None
        before = item.get("before") or {}
        after = item.get("after") or {}
        if status_change and config.trigger_mode == "status":
            old = str(before.get("status") or "").casefold() == config.status.casefold()
            new = str(after.get("status") or "").casefold() == config.status.casefold()
            entered = new and not old
            exited = old and not new
        elif tag_change:
            def has_tag(value):
                return isinstance(value, list) and any(str(x.get("name", "")).casefold() == config.tag.casefold() for x in value if isinstance(x, dict))
            entered = has_tag(item.get("after")) and not has_tag(item.get("before"))
            exited = has_tag(item.get("before")) and not has_tag(item.get("after"))
        else:
            entered = exited = False
        if event == "taskDeleted" or (event == "taskUpdated" and field in {"archived", "archive"} and after is True):
            exited = True
        output.append((key, Transition(task_id, entered, utcnow(), stamp,
            str((item.get("user") or {}).get("id")) if (item.get("user") or {}).get("id") is not None else None,
            key), exited, item))
    return output


def minimal_payload(payload: dict, item: dict | None) -> dict:
    """Keep only fields needed for timer decisions; discard descriptions and emails."""
    result = {"webhook_id": payload["webhook_id"], "task_id": payload["task_id"], "event": payload["event"]}
    if item and payload["event"] != "taskDeleted":
        field = item.get("field")
        event_item = {"id": item["id"], "field": field, "date": item.get("date"),
                      "user": {"id": (item.get("user") or {}).get("id")}}
        if field == "status":
            event_item["before"] = {"status": (item.get("before") or {}).get("status")}
            event_item["after"] = {"status": (item.get("after") or {}).get("status")}
        elif field == "tag":
            for side in ("before", "after"):
                value = item.get(side)
                event_item[side] = [{"name": x.get("name")} for x in value if isinstance(x, dict)] if isinstance(value, list) else None
        elif field in {"archived", "archive"}:
            event_item["after"] = item.get("after") is True
        result["history_items"] = [event_item]
    return result


def create_app(config, store_factory):
    try:
        from fastapi import FastAPI, HTTPException, Request
    except ImportError as exc:
        raise RuntimeError("install the webhook extra: pip install '.[webhook]'") from exc
    app = FastAPI()

    @app.post("/clickup/webhook")
    async def receive(request: Request):
        body = await request.body()
        if not verify_signature(config.webhook_secret, body, request.headers.get("X-Signature", "")):
            raise HTTPException(401, "invalid signature")
        try:
            payload = json.loads(body)
            events = parse_events(payload, config)
        except (ValueError, KeyError, TypeError) as exc:
            raise HTTPException(400, "invalid payload") from exc
        store = store_factory(lock=False)
        try:
            for key, _, _, item in events:
                store.ingest(key, config.webhook_id, str(payload["task_id"]), minimal_payload(payload, item))
        finally:
            store.close()
        return {"accepted": True}

    return app
