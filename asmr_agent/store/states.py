"""Per-video state machine. See brain/design.md#state-machine-per-video."""

GENERATING = "generating"
VALIDATED = "validated"
AWAITING_APPROVAL = "awaiting_approval"
APPROVED = "approved"
EDIT_REQUESTED = "edit_requested"
REJECTED = "rejected"
EXPIRED = "expired"
UPLOADING = "uploading"
UPLOADED = "uploaded"
FAILED_UPLOAD = "failed_upload"
FAILED_GENERATE = "failed_generate"

ALL_STATES = (
    GENERATING, VALIDATED, AWAITING_APPROVAL, APPROVED, EDIT_REQUESTED,
    REJECTED, EXPIRED, UPLOADING, UPLOADED, FAILED_UPLOAD, FAILED_GENERATE,
)

TRANSITIONS = {
    GENERATING: {VALIDATED, FAILED_GENERATE},
    VALIDATED: {AWAITING_APPROVAL},
    AWAITING_APPROVAL: {APPROVED, EDIT_REQUESTED, REJECTED, EXPIRED},
    APPROVED: {UPLOADING},
    UPLOADING: {UPLOADED, FAILED_UPLOAD},
    # Retry only the platform that failed (design.md, Store).
    FAILED_UPLOAD: {UPLOADING},
}


class InvalidTransition(Exception):
    pass


class StateConflict(Exception):
    """The video's state changed underneath us (e.g. poll vs. an approval click)."""


def check(from_state: str, to_state: str) -> None:
    if to_state not in TRANSITIONS.get(from_state, set()):
        raise InvalidTransition(f"{from_state} -> {to_state} is not allowed")
