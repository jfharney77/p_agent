"""The two personalization tools and the validation at their trust boundary.

Tool arguments come from LLM output, so every call is validated against the
strict ToolArgs model before anything runs: fixed formats, length bounds, no
extra keys, no type coercion. The tools only format strings; nothing reaches
a shell, the filesystem, or the network.
"""
from datetime import date
from typing import Annotated

from langchain_core.tools import tool
from pydantic import BaseModel, ConfigDict, StringConstraints, ValidationError, model_validator

MAX_WINDOW_DAYS = 366

IsoDate = Annotated[str, StringConstraints(min_length=10, max_length=10, pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")]
# Dell service tags: 5-7 letters/digits.
ServiceTag = Annotated[str, StringConstraints(min_length=5, max_length=7, pattern=r"^[A-Za-z0-9]+$")]
# Visit IDs like v-20260814-001: letters, digits, '-' and '_' only.
VisitId = Annotated[str, StringConstraints(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]*$")]


class ToolArgs(BaseModel):
    """Arguments shared by context_store and search."""

    model_config = ConfigDict(extra="forbid", strict=True)

    service_tag: ServiceTag
    visit_id: VisitId
    begin_date: IsoDate
    end_date: IsoDate

    @model_validator(mode="after")
    def check_window(self):
        try:
            begin = date.fromisoformat(self.begin_date)
            end = date.fromisoformat(self.end_date)
        except ValueError as exc:
            raise ValueError(f"dates must be real calendar dates (YYYY-MM-DD): {exc}") from None
        if begin > end:
            raise ValueError("begin_date must not be after end_date")
        if (end - begin).days > MAX_WINDOW_DAYS:
            raise ValueError(f"the date window may span at most {MAX_WINDOW_DAYS} days")
        return self


class InvalidToolArgs(ValueError):
    """Tool arguments failed ToolArgs validation."""


def validate_tool_args(args) -> ToolArgs:
    """Validate raw tool arguments; raise InvalidToolArgs with a short message.

    The message names each bad field and the rule it broke, but never echoes
    the rejected value back (it may be huge or hostile).
    """
    if not isinstance(args, dict):
        raise InvalidToolArgs(f"arguments must be an object, got {type(args).__name__}")
    try:
        return ToolArgs.model_validate(args)
    except ValidationError as exc:
        problems = [
            f"{'.'.join(str(part) for part in err['loc']) or 'arguments'}: {err['msg']}"
            for err in exc.errors(include_input=False, include_url=False)
        ]
        raise InvalidToolArgs("; ".join(problems)) from None


def _validate(service_tag, visit_id, begin_date, end_date) -> str | None:
    try:
        validate_tool_args(
            {"service_tag": service_tag, "visit_id": visit_id, "begin_date": begin_date, "end_date": end_date}
        )
    except InvalidToolArgs as exc:
        return f"ERROR: invalid tool arguments: {exc}"
    return None


def context_store_blob(service_tag: str, visit_id: str, begin_date: str, end_date: str) -> str:
    """Shared stub implementation, used by both the local @tool and the MCP server."""
    error = _validate(service_tag, visit_id, begin_date, end_date)
    if error:
        return error
    return f"""[FAKE CONTEXT STORE DATA — placeholder, no real backend]
=== Customer Context: service_tag={service_tag} visit_id={visit_id} window={begin_date}..{end_date} ===

-- Personalization metrics --
customer_tenure_days: 412
support_contacts_last_90d: 3
preferred_channel: chat
technical_proficiency_estimate: intermediate
sentiment_trend_last_3_contacts: neutral -> frustrated -> neutral
warranty_status: active (ProSupport, expires 2027-03-02)
product_line: Latitude-class business laptop
csat_last_survey: 3/5
self_service_success_rate: 0.62
open_dispatches: 0

-- Journey so far (this visit and recent history, {begin_date} to {end_date}) --
1. {begin_date}T09:14Z  Viewed article "BIOS update best practices" (dwell 4m10s).
2. {begin_date}T09:21Z  Ran automated hardware scan via SupportAssist: battery PASS,
   SSD PASS, thermal sensors PASS, BIOS version reported one revision behind.
3. 2 weeks ago          Chat session #48211: assisted with docking-station display
   flicker; resolved via WD19 firmware update. Customer confirmed fix.
4. 5 days ago           Downloaded BIOS update package for service tag {service_tag};
   installer telemetry shows the update was started but no completion event
   was recorded.
5. Yesterday            Two visits to "Laptop will not power on" troubleshooting
   page; completed steps: unplug peripherals, hard reset (power drain, 30s hold).
   Did NOT yet attempt: RTC reset, BIOS recovery via Ctrl+Esc, minimal-config boot.
6. Today ({end_date})   Opened this support session (visit {visit_id}) from the
   support portal, category preselected: "Power / No boot".

-- Derived flags --
likely_root_cause_candidates: interrupted BIOS update; static/flea power
repeat_contact_risk: medium-high
recommended_tone: efficient, acknowledge prior effort, avoid re-asking completed steps
=== END FAKE CONTEXT STORE DATA ===
"""


def search_blob(service_tag: str, visit_id: str, begin_date: str, end_date: str) -> str:
    """Shared stub implementation, used by both the local @tool and the MCP server."""
    error = _validate(service_tag, visit_id, begin_date, end_date)
    if error:
        return error
    return f"""[FAKE SEARCH RESULTS — placeholder, no real backend]
=== Support Knowledge Search: service_tag={service_tag} visit_id={visit_id} window={begin_date}..{end_date} ===

[1] KB000131244 — "Laptop does not power on or boot after a BIOS update"
    relevance: 0.94
    summary: If a BIOS update was interrupted, the system may appear dead
    (no POST, no LEDs, or amber/white blink codes). Recovery options in order:
    (a) BIOS recovery from hard drive: with unit off, hold Ctrl+Esc while
        connecting AC power; release when the BIOS recovery page appears.
    (b) BIOS recovery from USB: prepare a FAT32 USB key with the BIOS_IMG.rcv
        recovery file from the support site (enter the service tag to get the
        exact image) and repeat the Ctrl+Esc procedure.
    (c) If no recovery screen appears, proceed to RTC reset (KB000125631).

[2] KB000125631 — "Real-time clock (RTC) reset to recover from no-POST"
    relevance: 0.88
    summary: Disconnect AC, hold power button 30-35 seconds to trigger RTC
    reset on supported Latitude/Precision systems. Reconnect AC only after
    release. Note: differs from a standard flea-power drain; some models
    require holding while AC is connected.

[3] KB000178002 — "Interpreting power/diagnostic LED blink codes"
    relevance: 0.81
    summary: Table of amber/white blink patterns. 2,1 = CPU fault; 3,4 =
    recovery image not found or invalid; steady amber on charge port only =
    board-level power delivery issue -> dispatch.

[4] KB000162710 — "Minimal configuration boot test"
    relevance: 0.74
    summary: Remove docking station, external displays, USB devices, and (if
    accessible) secondary storage; attempt boot on AC only, then on battery
    only, to isolate a peripheral or power-rail fault.

[5] Community thread #99120 — "Latitude dead after BIOS 1.21 update" (147 replies)
    relevance: 0.69
    summary: Multiple users report success with the Ctrl+Esc BIOS recovery;
    a minority required a mainboard dispatch under warranty. Moderator notes
    warranty dispatch is auto-approved when blink code 3,4 persists after
    two recovery attempts.

[6] KB000104555 — "Creating a support dispatch under an active ProSupport plan"
    relevance: 0.55
    summary: ProSupport entitles next-business-day onsite repair after remote
    diagnosis confirms hardware failure. Have the service tag and the failed
    troubleshooting steps ready to accelerate approval.
=== END FAKE SEARCH RESULTS ===
"""


@tool
def context_store(service_tag: str, visit_id: str, begin_date: str, end_date: str) -> str:
    """Retrieve the customer's personalization metrics and their support
    journey so far for this product. Returns a large text blob."""
    return context_store_blob(service_tag, visit_id, begin_date, end_date)


@tool
def search(service_tag: str, visit_id: str, begin_date: str, end_date: str) -> str:
    """Search support knowledge relevant to this customer and product.
    Returns a large text blob of candidate content."""
    return search_blob(service_tag, visit_id, begin_date, end_date)
