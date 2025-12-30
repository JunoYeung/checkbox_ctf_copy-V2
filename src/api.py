import asyncio
import json
import traceback
import uuid

from datetime import datetime
from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from src.checkbox_pipeline import CheckboxPipeline
from src.config import settings
from src.logging import logger_modules
from src.data_model import (
    SubmitTaskResponse,
    CheckboxAnalysisResponse,
)

router = APIRouter(prefix="/checkbox", tags=["checkbox"])
logger = logger_modules["checkbox.api"]


@router.post("/submit", response_model=SubmitTaskResponse)
async def submit_checkbox_task(
    request: Request,
    image_file: UploadFile = File(...),
    extra: str | None = Form(None),
    gcs_folder_name: str | None = Form(None),
):
    """
    Submit an asynchronous task of checkbox analysis.

    Args:
        image_file: The image file to be analyzed.
        extra: Optional JSON string containing additional information.
        gcs_folder_name: Optional GCS folder name. If not provided, defaults to "checkbox_analysis".

    Returns:
        The request response json containing a request_id.
    """

    # Create an unique request ID
    request_id = str(uuid.uuid4())

    try:
        # Validate and parse extra if provided
        extra_dict = None
        if extra is not None:
            try:
                extra_dict = json.loads(extra)
            except json.JSONDecodeError as e:
                logger.error(f"Invalid JSON in extra parameter: {e}")
                raise HTTPException(
                    status_code=400,
                    detail=f"Invalid JSON in extra parameter: {str(e)}",
                )

        # Read the image file.
        image_bytes = await image_file.read()

        # Create the pipeline.
        redis_client = request.app.state.redis_client
        gcs_client = getattr(request.app.state, "gcs_client", None)
        gcs_bucket_name = getattr(request.app.state, "gcs_bucket_name", None)
        pipeline = CheckboxPipeline(
            redis_client,
            request_id,
            image_bytes,
            gcs_client=gcs_client,
            gcs_bucket_name=gcs_bucket_name,
            gcs_folder_name=gcs_folder_name or "checkbox_analysis",
        )

        # Start the checkbox analysis task in the background
        asyncio.create_task(pipeline.checkbox_analysis())

        response = SubmitTaskResponse(
            request_id=request_id,
            status="PENDING",
            created_at=datetime.now(),
            extra=extra_dict,
        )

        # Save response to Redis with TTL
        await redis_client.set(
            pipeline.redis_key,
            response.model_dump_json(),
            ex=settings.redis_ttl_seconds,
        )
        logger.success(f"Checkbox task {request_id} response saved to Redis.")

        return response.model_dump()

    except HTTPException:
        raise
    except Exception as e:
        error_detail = traceback.format_exc()
        logger.error(f"Checkbox task {request_id} creation failed: {e}\n{error_detail}")
        raise HTTPException(status_code=500, detail=f"Unexpected error: {e}")


@router.post("/result/{request_id}", response_model=CheckboxAnalysisResponse)
async def get_checkbox_result(request: Request, request_id: str):
    """
    Get the result of the checkbox analysis task.

    Args:
        request_id: The request ID of the checkbox analysis task.

    Returns:
        The result of the checkbox analysis task.
    """
    try:
        # Get Redis client and construct the key
        redis_client = request.app.state.redis_client
        redis_key = f"checkbox:{request_id}"

        # Retrieve data from Redis
        redis_data = await redis_client.get(redis_key)

        if redis_data is None:
            logger.warning(f"Checkbox task {request_id} not found in Redis.")
            raise HTTPException(
                status_code=404,
                detail=f"Checkbox analysis task with request_id {request_id} not found.",
            )

        # Parse JSON data
        data = json.loads(redis_data)

        # Check if status is pending
        status = data.get("status", "").upper()
        if status == "PENDING":
            # Parse date strings to datetime objects if they are strings
            if isinstance(data.get("created_at"), str):
                data["created_at"] = datetime.fromisoformat(data["created_at"])

            # For PENDING status, use created_at as updated_at
            # and ensure all required fields are present
            if "updated_at" not in data:
                data["updated_at"] = data["created_at"]
            elif isinstance(data.get("updated_at"), str):
                data["updated_at"] = datetime.fromisoformat(data["updated_at"])

            # Return CheckboxAnalysisResponse for pending tasks
            response = CheckboxAnalysisResponse(**data)
            logger.success(f"Checkbox task {request_id} status is still PENDING.")
            return response.model_dump(by_alias=True)

        # Parse date strings to datetime objects if they are strings
        if isinstance(data.get("created_at"), str):
            data["created_at"] = datetime.fromisoformat(data["created_at"])
        if isinstance(data.get("updated_at"), str):
            data["updated_at"] = datetime.fromisoformat(data["updated_at"])

        # Create and return response
        response = CheckboxAnalysisResponse(**data)
        logger.success(f"Checkbox task {request_id} result retrieved from Redis.")
        return response.model_dump(by_alias=True)

    except HTTPException:
        raise
    except Exception as e:
        error_detail = traceback.format_exc()
        logger.error(
            f"Failed to retrieve checkbox task {request_id} result: {e}\n{error_detail}"
        )
        raise HTTPException(status_code=500, detail=f"Unexpected error: {e}")

