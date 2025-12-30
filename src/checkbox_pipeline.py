import asyncio
import json
import io
from datetime import datetime
from typing import Dict, Optional

from google.genai import types
from PIL import Image
from pydantic import BaseModel

from src.config import settings
from src.data_model import (
    ClaimFormCheckboxResult,
    CheckboxAnalysisResponse,
    MutuallyExclusiveSelection,
    MultiSelectSelection,
    GENERATE_CONFIG_CHECKBOX,
)
from src.gemini_service import GeminiAPI
from src.region_cropping import RegionCropping
from src.checkbox_prompts import (
    CHECKBOX_SYSTEM_INSTRUCTION,
    get_mutually_exclusive_prompt,
    get_multi_select_prompt,
)
from src.logging import logger_modules

logger = logger_modules["checkbox.pipeline"]


class CheckboxPipeline:
    def __init__(
        self,
        redis_client,
        request_id: str,
        image_bytes: bytes,
        gcs_client=None,
        gcs_bucket_name: str | None = None,
        gcs_folder_name: str = "checkbox_analysis",
    ):
        self.redis_client = redis_client
        self.request_id = request_id
        self.image_bytes = image_bytes
        self.gcs_client = gcs_client
        self.gcs_bucket_name = gcs_bucket_name
        self.gcs_folder_name = gcs_folder_name

        self.client = GeminiAPI(
            project_id=settings.gemini_project_id,
            location=settings.gemini_location,
        )
        self.region_cropper = RegionCropping()
        self.redis_key = f"checkbox:{self.request_id}"

        # Detect MIME type from image bytes
        with Image.open(io.BytesIO(self.image_bytes)) as image:
            format_to_mime = {
                "PNG": "image/png",
                "JPEG": "image/jpeg",
                "JPG": "image/jpeg",
            }
            self.mime_type = format_to_mime.get(image.format, "image/png")

    async def recognize_mutually_exclusive(
        self, option1_name: str, option2_name: str, region_dict: Dict[str, bytes]
    ) -> Optional[str]:
        """
        Recognize mutually exclusive checkbox pair (choose one only).

        Args:
            option1_name: Name of first option
            option2_name: Name of second option
            region_dict: Dictionary mapping field names to cropped image bytes

        Returns:
            Selected option name, or None if recognition failed
        """
        if option1_name not in region_dict or option2_name not in region_dict:
            return None

        prompt = get_mutually_exclusive_prompt(option1_name, option2_name)

        content_list = types.Content(
            role="user",
            parts=[
                types.Part.from_text(text=prompt),
                types.Part.from_text(text=f"Image for {option1_name}:"),
                types.Part.from_bytes(
                    data=region_dict[option1_name], mime_type="image/png"
                ),
                types.Part.from_text(text=f"Image for {option2_name}:"),
                types.Part.from_bytes(
                    data=region_dict[option2_name], mime_type="image/png"
                ),
            ],
        )

        # Use dynamic schema based on option names
        class DynamicSelection(BaseModel):
            selected_option: str

        response_dict = await self.client.get_validated_response(
            system_instruction=CHECKBOX_SYSTEM_INSTRUCTION,
            contents=[content_list],
            data_schema=DynamicSelection,
            config=GENERATE_CONFIG_CHECKBOX,
        )

        if response_dict and "selected_option" in response_dict:
            return response_dict["selected_option"]
        return None

    async def recognize_multi_select(
        self, option1_name: str, option2_name: str, region_dict: Dict[str, bytes]
    ) -> Optional[str]:
        """
        Recognize multi-select checkbox pair (allow both or none).

        Args:
            option1_name: Name of first option
            option2_name: Name of second option
            region_dict: Dictionary mapping field names to cropped image bytes

        Returns:
            Selected option(s): option1_name, option2_name, "both", or "none"
        """
        if option1_name not in region_dict or option2_name not in region_dict:
            return None

        prompt = get_multi_select_prompt(option1_name, option2_name)

        content_list = types.Content(
            role="user",
            parts=[
                types.Part.from_text(text=prompt),
                types.Part.from_text(text=f"Image for {option1_name}:"),
                types.Part.from_bytes(
                    data=region_dict[option1_name], mime_type="image/png"
                ),
                types.Part.from_text(text=f"Image for {option2_name}:"),
                types.Part.from_bytes(
                    data=region_dict[option2_name], mime_type="image/png"
                ),
            ],
        )

        # Use dynamic schema
        class DynamicMultiSelect(BaseModel):
            selected_option: str

        response_dict = await self.client.get_validated_response(
            system_instruction=CHECKBOX_SYSTEM_INSTRUCTION,
            contents=[content_list],
            data_schema=DynamicMultiSelect,
            config=GENERATE_CONFIG_CHECKBOX,
        )

        if response_dict and "selected_option" in response_dict:
            return response_dict["selected_option"]
        return None

    def convert_mutually_exclusive_result(
        self, result: Dict[str, bool | None], selected_option: Optional[str], option1: str, option2: str
    ):
        """Convert mutually exclusive recognition result to result dict."""
        if selected_option == option1:
            result[option1] = True
            result[option2] = False
        elif selected_option == option2:
            result[option1] = False
            result[option2] = True
        else:
            # Recognition failed, default both to False
            result[option1] = False
            result[option2] = False

    def convert_multi_select_result(
        self,
        result: Dict[str, bool | None],
        selected_option: Optional[str],
        option1: str,
        option2: str,
    ):
        """Convert multi-select recognition result to result dict."""
        if selected_option == option1:
            result[option1] = True
            result[option2] = False
        elif selected_option == option2:
            result[option1] = False
            result[option2] = True
        elif selected_option == "both":
            result[option1] = True
            result[option2] = True
        elif selected_option == "none":
            result[option1] = False
            result[option2] = False
        else:
            # Recognition failed, default both to False
            result[option1] = False
            result[option2] = False

    async def checkbox_analysis(self) -> None:
        """Main checkbox analysis pipeline."""
        # Get or initialize cached response
        redis_data = await self.redis_client.get(self.redis_key)
        cached_data = (
            json.loads(redis_data)
            if redis_data
            else {
                "request_id": self.request_id,
                "status": "PENDING",
                "created_at": datetime.now().isoformat(),
            }
        )

        errors_track = []
        result_dict: Dict[str, bool | None] = {
            "new_claim": False,
            "further_claim": False,
            "hospital_reimbursement": False,
            "hospital_cash": False,
            "weekly_indemnity": False,
            "medical_reimbursement": False,
            "consultant_or_broker": False,
            "policy_owner": False,
            "faster_payment_service": None,
            "cheque": None,
        }

        try:
            # Step 1: Get bounding boxes from Document AI
            logger.info(f"Getting bounding boxes for request {self.request_id}")
            bbox_dict = await self.region_cropper.get_bbox(self.image_bytes)
            if not bbox_dict:
                errors_track.append("Failed to get bounding boxes from Document AI")
                raise ValueError("No bounding boxes found")

            # Special handling for cheque and faster_payment_service
            # If these fields are not detected in bbox_dict, set them to None (null)
            if "cheque" not in bbox_dict:
                result_dict["cheque"] = None
                logger.info("cheque field not found in bbox_dict, set to null")
            
            if "faster_payment_service" not in bbox_dict:
                result_dict["faster_payment_service"] = None
                logger.info("faster_payment_service field not found in bbox_dict, set to null")

            # Step 2: Crop regions
            logger.info(f"Cropping regions for request {self.request_id}")
            region_dict = await self.region_cropper.crop_region(
                self.image_bytes, bbox_dict
            )
            if not region_dict:
                errors_track.append("Failed to crop regions")
                raise ValueError("No regions cropped")

            # Step 3: Recognize checkbox pairs (only if both fields exist in bbox_dict)
            
            # Pair 1: new_claim vs further_claim (mutually exclusive)
            if "new_claim" in bbox_dict and "further_claim" in bbox_dict:
                logger.info("Recognizing new_claim vs further_claim")
                selected = await self.recognize_mutually_exclusive(
                    "new_claim", "further_claim", region_dict
                )
                if selected is None:
                    errors_track.append("Failed to recognize new_claim vs further_claim")
                self.convert_mutually_exclusive_result(
                    result_dict, selected, "new_claim", "further_claim"
                )

            # Pair 2: hospital_reimbursement vs hospital_cash (multi-select)
            if (
                "hospital_reimbursement" in bbox_dict
                and "hospital_cash" in bbox_dict
            ):
                logger.info("Recognizing hospital_reimbursement vs hospital_cash")
                selected = await self.recognize_multi_select(
                    "hospital_reimbursement", "hospital_cash", region_dict
                )
                if selected is None:
                    errors_track.append(
                        "Failed to recognize hospital_reimbursement vs hospital_cash"
                    )
                self.convert_multi_select_result(
                    result_dict,
                    selected,
                    "hospital_reimbursement",
                    "hospital_cash",
                )

            # Pair 3: weekly_indemnity vs medical_reimbursement (multi-select)
            if (
                "weekly_indemnity" in bbox_dict
                and "medical_reimbursement" in bbox_dict
            ):
                logger.info("Recognizing weekly_indemnity vs medical_reimbursement")
                selected = await self.recognize_multi_select(
                    "weekly_indemnity", "medical_reimbursement", region_dict
                )
                if selected is None:
                    errors_track.append(
                        "Failed to recognize weekly_indemnity vs medical_reimbursement"
                    )
                self.convert_multi_select_result(
                    result_dict,
                    selected,
                    "weekly_indemnity",
                    "medical_reimbursement",
                )

            # Pair 4: consultant_or_broker vs policy_owner (mutually exclusive)
            if (
                "consultant_or_broker" in bbox_dict
                and "policy_owner" in bbox_dict
            ):
                logger.info("Recognizing consultant_or_broker vs policy_owner")
                selected = await self.recognize_mutually_exclusive(
                    "consultant_or_broker", "policy_owner", region_dict
                )
                if selected is None:
                    errors_track.append(
                        "Failed to recognize consultant_or_broker vs policy_owner"
                    )
                self.convert_mutually_exclusive_result(
                    result_dict,
                    selected,
                    "consultant_or_broker",
                    "policy_owner",
                )

            # Pair 5: faster_payment_service vs cheque (mutually exclusive)
            # Only recognize if both fields were detected in bbox_dict
            # If either field is not detected, it was already set to None (null) above
            # We only proceed with recognition if both fields are present
            if (
                "faster_payment_service" in bbox_dict
                and "cheque" in bbox_dict
            ):
                logger.info("Recognizing faster_payment_service vs cheque")
                selected = await self.recognize_mutually_exclusive(
                    "faster_payment_service", "cheque", region_dict
                )
                if selected is None:
                    errors_track.append(
                        "Failed to recognize faster_payment_service vs cheque"
                    )
                self.convert_mutually_exclusive_result(
                    result_dict,
                    selected,
                    "faster_payment_service",
                    "cheque",
                )
            else:
                # If either field was not detected, ensure they are set to None (null)
                # (already set above, but ensure consistency here)
                if "faster_payment_service" not in bbox_dict:
                    result_dict["faster_payment_service"] = None
                if "cheque" not in bbox_dict:
                    result_dict["cheque"] = None
                logger.info(
                    "faster_payment_service or cheque not detected in bbox_dict, skipped recognition (values set to null)"
                )

            # Create final result
            result_dict["errors"] = errors_track
            checkbox_result = ClaimFormCheckboxResult(**result_dict)

            cached_data["status"] = "COMPLETED"
            cached_data["checkbox_results"] = checkbox_result.model_dump()
            cached_data["message"] = None

        except Exception as e:
            logger.exception(f"Checkbox analysis failed for request {self.request_id}: {e}")
            cached_data["status"] = "FAILED"
            cached_data["checkbox_results"] = None
            cached_data["message"] = f"Checkbox analysis failed: {str(e)}"

        # Convert date strings from Redis to datetime objects if needed
        if isinstance(cached_data.get("created_at"), str):
            cached_data["created_at"] = datetime.fromisoformat(
                cached_data["created_at"]
            )

        cached_data["updated_at"] = datetime.now()

        # Create response object
        response = CheckboxAnalysisResponse(**cached_data)

        # Write final result back to Redis with TTL
        await self.redis_client.set(
            self.redis_key,
            response.model_dump_json(by_alias=True),
            ex=settings.redis_ttl_seconds,
        )

        # Save final result to Google Cloud Storage
        await self.save_to_gcs(response)

        # The image is no longer needed after analysis is complete
        self.image_bytes = None
        logger.success(f"Checkbox analysis completed for request {self.request_id}")

    async def save_to_gcs(self, response: CheckboxAnalysisResponse) -> None:
        """Save the checkbox analysis response to Google Cloud Storage."""
        if not self.gcs_client or not self.gcs_bucket_name:
            return

        try:
            bucket = self.gcs_client.bucket(self.gcs_bucket_name)
            blob_path = f"{self.gcs_folder_name}/{self.request_id}.json"
            blob = bucket.blob(blob_path)

            blob.upload_from_string(
                response.model_dump_json(by_alias=True),
                content_type="application/json",
            )
            logger.success(
                f"Checkbox analysis result for {self.request_id} saved to GCS: {blob_path}"
            )
        except Exception as e:
            logger.error(
                f"Failed to save checkbox analysis result to GCS for {self.request_id}: {e}"
            )

