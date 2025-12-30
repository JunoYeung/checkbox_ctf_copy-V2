import asyncio
import copy
import json
import os


from google import genai
from google.genai import types
from pydantic import BaseModel
from src.logging import logger_modules


logger = logger_modules["checkbox.utils"]

GEMINI_SAFETY_SETTINGS = [
    types.SafetySetting(category="HARM_CATEGORY_HATE_SPEECH", threshold="OFF"),
    types.SafetySetting(category="HARM_CATEGORY_DANGEROUS_CONTENT", threshold="OFF"),
    types.SafetySetting(category="HARM_CATEGORY_SEXUALLY_EXPLICIT", threshold="OFF"),
    types.SafetySetting(category="HARM_CATEGORY_HARASSMENT", threshold="OFF"),
]


def data_validation(response_text: str, data_model: BaseModel) -> dict | None:
    try:
        response_data = json.loads(response_text)
        validated_data = data_model.model_validate(response_data)
        return validated_data.model_dump(exclude_none=False)
    except Exception as e:
        logger.error(f"Error validating data: {str(e)}")
        return None


class GeminiAPI:
    def __init__(self, project_id: str = None, location: str = None):
        """
        Initialize Gemini API client.
        
        Args:
            project_id: Google Cloud project ID (optional, will use environment variable if not provided)
            location: Google Cloud location (optional, defaults to 'us-central1' if not provided)
        
        Raises:
            ValueError: If project_id cannot be determined from parameters or environment variables
        """
        # Get project and location from parameters, environment variables
        project = project_id or os.getenv("GOOGLE_CLOUD_PROJECT") or os.getenv("GCP_PROJECT")
        location = location or os.getenv("GOOGLE_CLOUD_LOCATION") or "us-central1"
        
        # Vertex AI requires explicit project ID
        if not project:
            raise ValueError(
                "Project ID is required. Please provide project_id parameter or set "
                "GOOGLE_CLOUD_PROJECT or GCP_PROJECT environment variable."
            )
        
        # Initialize client with explicit project and location
        self.client = genai.Client(vertexai=True, project=project, location=location)
        self.model = os.getenv("DEFAULT_GEMINI_MODEL", "gemini-2.5-pro")
        self.safety_settings = GEMINI_SAFETY_SETTINGS
        self.config = types.GenerateContentConfig(temperature=0, seed=0, safety_settings=self.safety_settings)

    async def connection_check(self) -> bool:
        """Async version of connection check for startup validation."""
        try:
            response = await asyncio.wait_for(
                self.client.aio.models.generate_content(
                    model=self.model,
                    contents="Say 'Connection successful' if you can read this.",
                ),
                timeout=60,
            )
            return response.text is not None and len(response.text) > 0
        except Exception as e:
            logger.error(f"Gemini API connection check failed: {e}")
            return False

    async def get_response(
        self,
        system_instruction: str,
        contents: list[types.Content],
        model: str = None,
        config: types.GenerateContentConfig = None,
        timeout: int = 240,
    ) -> types.GenerateContentResponse | None:
        """Get the response from the Gemini API."""

        if model is None:
            model = self.model

        try:
            # Merge the base config with the provided config
            base_config_dict = self.config.model_dump(exclude_none=True)
            if config is not None:
                provided_config_dict = config.model_dump(exclude_none=True)
                merged_config_dict = {**base_config_dict, **provided_config_dict}
                configs = types.GenerateContentConfig(**merged_config_dict)
            else:
                configs = copy.deepcopy(self.config)
            # Set the system instruction
            configs.system_instruction = types.Part.from_text(text=system_instruction)

            response = await asyncio.wait_for(
                self.client.aio.models.generate_content(
                    model=model,
                    contents=contents,
                    config=configs,
                ),
                timeout=timeout,
            )
            return response
        except Exception as e:
            logger.error(f"Error getting response: {str(e)}")
            return None

    async def get_validated_response(
        self,
        system_instruction: str,
        contents: list[types.Content],
        data_schema: type[BaseModel],
        model: str = None,
        config: types.GenerateContentConfig = None,
        timeout: int = 240,
        max_retries: int = 4,
        retry_delay: float = 10.0,
    ) -> dict | None:
        """Get the validated response from the Gemini API.

        Args:
            system_instruction: System instruction for the API call
            contents: List of content items
            data_schema: Pydantic BaseModel class to validate response against (required)
            model: Model name (optional)
            config: GenerateContentConfig (optional)
            timeout: Timeout in seconds (default: 240)
            max_retries: Maximum number of retry attempts (default: 4)
            retry_delay: Average delay between retries in seconds (default: 10.0)

        Returns:
            Validated dict from model_dump() or None if all retries fail
        """
        if model is None:
            model = self.model

        for attempt in range(max_retries):
            try:
                # Call get_response
                response = await self.get_response(
                    system_instruction=system_instruction,
                    contents=contents,
                    model=model,
                    config=config,
                    timeout=timeout,
                )

                # Parse and validate the response
                if response is None:
                    raise ValueError("API returned None response")

                try:
                    if not response.candidates or not response.candidates[0].content.parts:
                        raise ValueError("Empty response from API")
                    response_text = response.candidates[0].content.parts[0].text
                    response_json = json.loads(response_text)
                    validated_data = data_schema.model_validate(response_json)
                    return validated_data.model_dump(mode="json", exclude_none=False)
                except Exception as validation_error:
                    # Validation failed, retry if attempts remain
                    if attempt < max_retries - 1:
                        logger.warning(
                            f"Validation failed (attempt {attempt + 1}/{max_retries}): {str(validation_error)}"
                        )
                        await asyncio.sleep(retry_delay)
                        continue
                    else:
                        logger.error(
                            f"Validation failed after {max_retries} attempts: {str(validation_error)}"
                        )
                        return None

            except Exception as e:
                # API call or other error, retry if attempts remain
                if attempt < max_retries - 1:
                    logger.warning(
                        f"Error in get_validated_response (attempt {attempt + 1}/{max_retries}): {str(e)}"
                    )
                    await asyncio.sleep(retry_delay)
                    continue
                else:
                    logger.error(
                        f"Error in get_validated_response after {max_retries} attempts: {str(e)}"
                    )
                    return None

        return None

