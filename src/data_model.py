from datetime import datetime
from google.genai import types
from pydantic import BaseModel, Field
from typing import Literal, Optional, Dict, Any


# Gemini API response models for checkbox selection
class MutuallyExclusiveSelection(BaseModel):
    """Model for mutually exclusive checkbox pairs (choose one only)."""
    selected_option: str


class MultiSelectSelection(BaseModel):
    """Model for multi-select checkbox pairs (allow both or none)."""
    selected_option: Literal[
        "hospital_reimbursement",
        "hospital_cash",
        "both",
        "none",
        "weekly_indemnity",
        "medical_reimbursement",
    ]


# Final result model - all 10 checkbox fields
class ClaimFormCheckboxResult(BaseModel):
    """Final checkbox analysis result with all 10 fields."""
    new_claim: bool = Field(default=False)  # true or false
    further_claim: bool = Field(default=False)
    hospital_reimbursement: bool = Field(default=False)
    hospital_cash: bool = Field(default=False)
    weekly_indemnity: bool = Field(default=False)
    medical_reimbursement: bool = Field(default=False)
    consultant_or_broker: bool = Field(default=False)
    policy_owner: bool = Field(default=False)
    faster_payment_service: bool | None = Field(default=None)  # true, false, or null
    cheque: bool | None = Field(default=None)  # true, false, or null
    errors: list[str] = Field(default_factory=list)


# API response models
class SubmitTaskResponse(BaseModel):
    """Response model for task submission."""
    request_id: str = Field(...)
    status: Literal["PENDING", "COMPLETED", "FAILED"] = Field(...)
    created_at: datetime = Field(...)
    extra: Optional[Dict[str, Any]] = Field(default=None)


class CheckboxAnalysisResponse(BaseModel):
    """Response model for checkbox analysis result."""
    request_id: str = Field(...)
    status: Literal["PENDING", "COMPLETED", "FAILED"] = Field(...)
    created_at: datetime = Field(...)
    updated_at: datetime = Field(...)
    checkbox_results: Optional[ClaimFormCheckboxResult] = Field(default=None)
    message: Optional[str] = Field(default=None)
    extra: Optional[Dict[str, Any]] = Field(default=None)


# Gemini API generation configs
GENERATE_CONFIG_CHECKBOX = types.GenerateContentConfig(
    temperature=1.0,
    seed=0,
    response_mime_type="application/json",
)

