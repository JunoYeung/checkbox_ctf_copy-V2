import yaml
from typing import List, Dict, Tuple
from pathlib import Path
import io
import statistics

import filetype
from PIL import Image

from google.api_core.client_options import ClientOptions
from google.cloud import documentai

from src.config import settings
from src.logging import logger_modules

logger = logger_modules["checkbox.utils"]


class RegionCropping:
    def __init__(
        self,
        project_id: str = None,
        location: str = None,
        processor_id: str = None,
        processor_version: str = None,
        schema_path: str = None,
    ):
        self.project_id = project_id or settings.documentai_project_id
        self.location = location or settings.documentai_location
        self.processor_id = processor_id or settings.documentai_processor_id
        self.processor_version = processor_version or settings.documentai_processor_version
        
        # Default schema path relative to src directory
        if schema_path is None:
            current_file = Path(__file__)
            schema_path = current_file.parent / "schema_bbox_extend.yaml"
        self.schema_path = schema_path

        if not self.project_id or not self.processor_id or not self.processor_version:
            raise ValueError(
                "Document AI configuration is required. Please set DOCUMENTAI_PROJECT_ID, "
                "DOCUMENTAI_PROCESSOR_ID, and DOCUMENTAI_PROCESSOR_VERSION in environment variables."
            )

        self.client = documentai.DocumentProcessorServiceAsyncClient(
            client_options=ClientOptions(api_endpoint=f"{self.location}-documentai.googleapis.com")
        )

        # Load schema
        self.schema = self._load_schema()

    def _load_schema(self) -> Dict:
        """Load the YAML schema file."""
        schema_path = Path(self.schema_path)
        if not schema_path.exists():
            raise FileNotFoundError(f"Schema file not found: {self.schema_path}")
        with open(schema_path, "r") as f:
            return yaml.safe_load(f)

    def get_version_path(self) -> str:
        return self.client.processor_version_path(
            self.project_id, self.location, self.processor_id, self.processor_version
        )

    def _calculate_character_dimensions(self, bbox_dict: Dict[str, List[float]]) -> Tuple[float, float]:
        """
        Calculate average character height and width using bbox_dict keys and character_count from schema.
        Each field is a single line, so we calculate from bounding boxes and character counts.
        Excludes outliers (more than 1.5x the average).
        Works with normalized coordinates (0 to 1).

        Args:
            bbox_dict: Dictionary mapping field names to bounding boxes [x_min, y_min, x_max, y_max]
                      in normalized coordinates (0 to 1)

        Returns:
            Tuple of (avg_char_height, avg_char_width) in normalized coordinates.
        """
        char_heights = []
        char_widths = []

        # Calculate character dimensions from bbox_dict keys using character_count from schema
        for field_name, bbox in bbox_dict.items():
            # Skip if field not in schema
            if field_name not in self.schema:
                continue

            # Get character_count from schema
            field_config = self.schema[field_name]
            character_count = field_config.get("character_count", 0)

            if character_count == 0:
                continue

            # Extract bbox coordinates (already normalized 0 to 1)
            x_min, y_min, x_max, y_max = bbox

            # Calculate dimensions in normalized coordinates
            width = x_max - x_min
            height = y_max - y_min

            # Calculate average character dimensions for this field
            if width > 0 and height > 0:
                char_width = width / character_count
                char_heights.append(height)
                char_widths.append(char_width)

        if not char_heights or not char_widths:
            # Fallback: use a default if no characters found
            return (0.0, 0.0)

        # Exclude min and max when calculating averages
        # Need at least 3 values to exclude min and max
        if len(char_heights) >= 3:
            sorted_heights = sorted(char_heights)
            # Remove min and max
            filtered_heights = sorted_heights[1:-1]
            avg_height = statistics.mean(filtered_heights)
        else:
            avg_height = statistics.mean(char_heights)

        if len(char_widths) >= 3:
            sorted_widths = sorted(char_widths)
            # Remove min and max
            filtered_widths = sorted_widths[1:-1]
            avg_width = statistics.mean(filtered_widths)
        else:
            avg_width = statistics.mean(char_widths)

        # Return normalized coordinates (already normalized)
        return (avg_height, avg_width)

    def _extend_bbox(
        self,
        bbox: List[float],
        char_height: float,
        char_width: float,
        extend_config: Dict,
    ) -> List[float]:
        """
        Extend bounding box based on character dimensions and extension multipliers.

        Args:
            bbox: [x_min, y_min, x_max, y_max] in normalized coordinates
            char_height: Average character height in normalized coordinates
            char_width: Average character width in normalized coordinates
            extend_config: Dictionary with 'top', 'bottom', 'left', 'right' multipliers

        Returns:
            Extended bbox [x_min, y_min, x_max, y_max] in normalized coordinates
        """
        x_min, y_min, x_max, y_max = bbox

        # Calculate extensions in normalized coordinates
        extend_top = extend_config.get("top", 0) * char_height
        extend_bottom = extend_config.get("bottom", 0) * char_height
        extend_left = extend_config.get("left", 0) * char_width
        extend_right = extend_config.get("right", 0) * char_width

        # Apply extensions
        x_min_ext = max(0.0, x_min - extend_left)
        y_min_ext = max(0.0, y_min - extend_top)
        x_max_ext = min(1.0, x_max + extend_right)
        y_max_ext = min(1.0, y_max + extend_bottom)

        return [x_min_ext, y_min_ext, x_max_ext, y_max_ext]

    async def crop_region(self, file_bytes: bytes, bbox_dict: Dict[str, List[float]]) -> Dict[str, bytes]:
        """
        Crop image regions based on extended bounding boxes for all keys in bbox_dict.

        Args:
            file_bytes: Input image file bytes
            bbox_dict: Dictionary mapping field names to bounding boxes [x_min, y_min, x_max, y_max]
                      in normalized coordinates (0 to 1)

        Returns:
            Dictionary mapping field names to cropped image bytes
        """
        if not bbox_dict:
            return {}

        # Convert file bytes to image once
        with io.BytesIO(file_bytes) as input_buffer:
            image = Image.open(input_buffer)
            # Load image into memory to avoid keeping file handle open
            image.load()
            img_width, img_height = image.size

            try:
                # Calculate character dimensions using bbox_dict and character_count from schema
                # bbox_dict already contains normalized coordinates (0 to 1)
                char_height, char_width = self._calculate_character_dimensions(bbox_dict)

                # Dictionary to store cropped regions
                cropped_regions = {}

                # Process each field in bbox_dict
                for field_name, bbox in bbox_dict.items():
                    # Check if field exists in schema and uses character_based extension
                    if field_name in self.schema:
                        field_config = self.schema[field_name]
                        if field_config.get("extend_method") == "character_based":
                            extend_config = field_config.get("extend_distance", {})
                            # Extend bounding box
                            extended_bbox = self._extend_bbox(bbox, char_height, char_width, extend_config)
                        else:
                            # Use original bbox if not character_based
                            extended_bbox = bbox
                    else:
                        # Use original bbox if field not in schema
                        extended_bbox = bbox

                    # Convert normalized bbox to pixel coordinates
                    x_min_px = int(extended_bbox[0] * img_width)
                    y_min_px = int(extended_bbox[1] * img_height)
                    x_max_px = int(extended_bbox[2] * img_width)
                    y_max_px = int(extended_bbox[3] * img_height)

                    # Ensure coordinates are within image bounds
                    x_min_px = max(0, min(x_min_px, img_width))
                    y_min_px = max(0, min(y_min_px, img_height))
                    x_max_px = max(0, min(x_max_px, img_width))
                    y_max_px = max(0, min(y_max_px, img_height))

                    # Skip if bbox is invalid (width or height is 0)
                    if x_max_px <= x_min_px or y_max_px <= y_min_px:
                        continue

                    # Crop image
                    cropped_image = image.crop((x_min_px, y_min_px, x_max_px, y_max_px))

                    try:
                        # Convert to bytes and explicitly close resources
                        with io.BytesIO() as output_buffer:
                            cropped_image.save(output_buffer, format="PNG")
                            cropped_regions[field_name] = output_buffer.getvalue()

                    finally:
                        cropped_image.close()

                return cropped_regions

            finally:
                image.close()

    async def process_document(self, file_bytes: bytes) -> documentai.Document:
        # Detect MIME type from file content
        file_type = filetype.guess(file_bytes)
        if file_type is not None:
            file_mime_type = file_type.mime
        else:
            raise ValueError("Could not determine MIME type from file bytes.")

        request = documentai.ProcessRequest(
            name=self.get_version_path(),
            raw_document=documentai.RawDocument(content=file_bytes, mime_type=file_mime_type),
        )
        result = await self.client.process_document(request=request)
        return result.document

    async def get_bbox(self, file_bytes: bytes) -> dict[str, List[float]]:
        """
        Extract bounding boxes from document entities.

        Returns:
            Dictionary mapping entity types to bounding boxes in [x_min, y_min, x_max, y_max] format.
            Coordinates are normalized (0.0 to 1.0).
        """
        document = await self.process_document(file_bytes)

        bbox_dict = {}
        for entity in document.entities:
            # Access bounding_poly through page_anchor.page_refs
            if entity.page_anchor and entity.page_anchor.page_refs:
                # Get the first page_ref (for single-page documents, there's typically one)
                for page_ref in entity.page_anchor.page_refs:
                    if page_ref.bounding_poly and page_ref.bounding_poly.normalized_vertices:
                        vertices = page_ref.bounding_poly.normalized_vertices
                        # Convert vertices to [x_min, y_min, x_max, y_max] format
                        x_coords = [vertex.x for vertex in vertices]
                        y_coords = [vertex.y for vertex in vertices]
                        x_min = min(x_coords)
                        y_min = min(y_coords)
                        x_max = max(x_coords)
                        y_max = max(y_coords)
                        # Use entity type as key, store the bounding box
                        bbox_dict[entity.type_] = [x_min, y_min, x_max, y_max]
                        break  # Use first page_ref for each entity

        return bbox_dict

