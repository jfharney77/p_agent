"""What the agent retains about a customer, and how it is removed.

See docs/data.md for the field-by-field inventory. In short:

- The profile is the set of `key: value` lines from the context store's
  "Personalization metrics" and "Derived flags" sections, saved after a run
  by the graph's action node. One JSON file per customer under PROFILE_DIR
  (default data/profiles/), named by a hash of the service tag.
- Learned fields expire PROFILE_RETENTION_DAYS (default 30) after the
  customer's last visit.
- Removing one field deletes it and adds its name to `suppressed`: the field
  is dropped from future context_store output before the LLM sees it and is
  never learned again. Deleting the whole profile removes the file.
"""
import hashlib
import json
import os
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

from pydantic import ConfigDict, TypeAdapter, ValidationError

from tools import InvalidToolArgs, ServiceTag

PROFILE_SECTIONS = ("-- Personalization metrics --", "-- Derived flags --")
FIELD_NAME = re.compile(r"[a-z][a-z0-9_]{0,63}")
FIELD_LINE = re.compile(r"^\s*([a-z][a-z0-9_]{0,63}):\s*(.*?)\s*$")


def default_profile_dir() -> Path:
    return Path(os.getenv("PROFILE_DIR") or Path(__file__).parent / "data" / "profiles")


def retention_days() -> int:
    return int(os.getenv("PROFILE_RETENTION_DAYS", "30"))


def _now() -> datetime:
    return datetime.now(UTC)


def text_of(output) -> str:
    """Plain text of a tool output: a string, or MCP content blocks."""
    if isinstance(output, str):
        return output
    if isinstance(output, list):
        return "".join(
            block.get("text", "") if isinstance(block, dict) else str(block) for block in output
        )
    return str(output)


def parse_profile_fields(customer_context: str) -> dict[str, str]:
    """Extract `key: value` lines from the profile sections of context_store output."""
    fields: dict[str, str] = {}
    in_section = False
    for line in customer_context.splitlines():
        stripped = line.strip()
        if stripped.startswith("--") or stripped.startswith("==="):
            in_section = stripped in PROFILE_SECTIONS
            continue
        if in_section:
            match = FIELD_LINE.match(line)
            if match:
                fields[match.group(1)] = match.group(2)
    return fields


def drop_fields(customer_context: str, names) -> str:
    """Remove the lines for the given profile fields from context_store output."""
    names = set(names)
    if not names:
        return customer_context
    kept = []
    in_section = False
    for line in customer_context.splitlines(keepends=True):
        stripped = line.strip()
        if stripped.startswith("--") or stripped.startswith("==="):
            in_section = stripped in PROFILE_SECTIONS
        elif in_section:
            match = FIELD_LINE.match(line)
            if match and match.group(1) in names:
                continue
        kept.append(line)
    return "".join(kept)


_service_tag = TypeAdapter(ServiceTag, config=ConfigDict(strict=True))


def check_service_tag(service_tag) -> str:
    """Validate with the tool-boundary rules and normalize case; raise InvalidToolArgs if bad."""
    try:
        return _service_tag.validate_python(service_tag).upper()
    except ValidationError:
        raise InvalidToolArgs("service_tag must be 5-7 letters or digits") from None


def subject_id(service_tag) -> str:
    """Stable pseudonymous id for one customer: names their profile file and
    tags their log entries, so both can be found and deleted together."""
    return hashlib.sha256(check_service_tag(service_tag).encode()).hexdigest()[:32]


def redact_user_state(text: str, service_tag: str | None) -> str:
    """Mask customer state for logs: profile field values and the service tag.

    Field names stay so a trace still shows what the model was told about;
    the values (docs/data.md, "Saved profile") do not.
    """
    if not isinstance(text, str) or not text:
        return text
    out = []
    in_section = False
    for line in text.splitlines(keepends=True):
        stripped = line.strip()
        if stripped.startswith("--") or stripped.startswith("==="):
            in_section = stripped in PROFILE_SECTIONS
        elif in_section:
            match = FIELD_LINE.match(line)
            if match:
                ending = "\n" if line.endswith("\n") else ""
                line = f"{line[:match.start(2)]}[redacted]{ending}"
        out.append(line)
    redacted = "".join(out)
    if service_tag:
        redacted = re.sub(re.escape(service_tag), "[service_tag]", redacted, flags=re.IGNORECASE)
    return redacted


class ProfileStore:
    def __init__(self, root: Path | None = None, retention: int | None = None, clock=_now):
        self.root = Path(root) if root is not None else default_profile_dir()
        self.retention = retention_days() if retention is None else retention
        self.clock = clock

    def _path(self, service_tag: str) -> Path:
        return self.root / f"{subject_id(service_tag)}.json"

    def _load(self, service_tag: str) -> dict | None:
        path = self._path(service_tag)
        if not path.exists():
            return None
        data = json.loads(path.read_text())
        if data.get("fields") and self._expired(data):
            data["fields"] = {}
            self._save(service_tag, data)
        return data

    def _save(self, service_tag: str, data: dict):
        path = self._path(service_tag)
        if not data.get("fields") and not data.get("suppressed"):
            path.unlink(missing_ok=True)
            return
        self.root.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2))
        tmp.replace(path)

    @staticmethod
    def _empty(service_tag: str) -> dict:
        return {"service_tag": check_service_tag(service_tag), "fields": {}, "suppressed": []}

    def _expired(self, data: dict) -> bool:
        updated = datetime.fromisoformat(data["updated_at"])
        return self.clock() - updated > timedelta(days=self.retention)

    def suppressed(self, service_tag: str) -> set[str]:
        data = self._load(service_tag)
        return set(data.get("suppressed", [])) if data else set()

    def record(self, service_tag: str, visit_id: str, customer_context: str) -> dict:
        """Save what this run's context_store output says about the customer."""
        now = self.clock().isoformat()
        data = self._load(service_tag) or self._empty(service_tag)
        suppressed = set(data.get("suppressed", []))
        for name, value in parse_profile_fields(customer_context).items():
            if name in suppressed:
                continue
            data["fields"][name] = {"value": value, "learned_at": now, "visit_id": visit_id}
        data["updated_at"] = now
        data["last_visit_id"] = visit_id
        self._save(service_tag, data)
        return data

    def view(self, service_tag: str) -> dict:
        """The profile as shown to the customer."""
        tag = check_service_tag(service_tag)
        data = self._load(service_tag)
        if not data:
            return {"service_tag": tag, "fields": [], "suppressed": [], "updated_at": None,
                    "expires_at": None, "retention_days": self.retention}
        expires = None
        if data.get("fields"):
            expires = (datetime.fromisoformat(data["updated_at"]) + timedelta(days=self.retention)).isoformat()
        return {
            "service_tag": tag,
            "fields": [{"name": name, **info} for name, info in sorted(data["fields"].items())],
            "suppressed": sorted(data.get("suppressed", [])),
            "updated_at": data.get("updated_at"),
            "expires_at": expires,
            "retention_days": self.retention,
        }

    def remove_field(self, service_tag: str, name: str) -> bool:
        """Forget one field and stop learning or using it."""
        if not isinstance(name, str) or not FIELD_NAME.fullmatch(name):
            raise InvalidToolArgs("field names are lowercase letters, digits, and underscores")
        data = self._load(service_tag) or self._empty(service_tag)
        existed = data["fields"].pop(name, None) is not None
        data["suppressed"] = sorted(set(data.get("suppressed", [])) | {name})
        data.setdefault("updated_at", self.clock().isoformat())
        self._save(service_tag, data)
        return existed

    def delete(self, service_tag: str) -> bool:
        """Delete the whole profile, including the suppression list."""
        path = self._path(service_tag)
        existed = path.exists()
        path.unlink(missing_ok=True)
        return existed

    def purge_expired(self) -> int:
        """Clear learned fields past retention in every profile. Returns the count cleared."""
        if not self.root.exists():
            return 0
        cleared = 0
        for path in self.root.glob("*.json"):
            data = json.loads(path.read_text())
            if data.get("fields") and self._expired(data):
                cleared += 1
                self._save(data["service_tag"], {**data, "fields": {}})
        return cleared
