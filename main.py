from dotenv import load_dotenv

# Load environment variables from .env file before importing settings
load_dotenv()


import src.api as api


from contextlib import asynccontextmanager
from fastapi import FastAPI
from google.cloud import storage
from loguru import logger
from redis import asyncio as aioredis


from src.config import settings
from src.gemini_service import GeminiAPI
from src.logging import setup_logging


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifecycle management: initialize resources and close connections."""
    setup_logging()
    logger.info("Application startup: Initializing resources...")

    # Create shared Redis connection pool
    try:
        redis_client = aioredis.from_url(
            settings.redis_url,
            max_connections=settings.redis_pool_size,
            socket_timeout=settings.redis_timeout,
            decode_responses=True,
        )
        await redis_client.ping()
        app.state.redis_client = redis_client
        logger.info("Redis connection pool created successfully.")
    except Exception as e:
        logger.exception(f"Failed to create Redis connection pool: {e}")
        raise

    # Check Gemini API connection
    try:
        gemini_client = GeminiAPI(
            project_id=settings.gemini_project_id,
            location=settings.gemini_location,
        )
        connection_success = await gemini_client.connection_check()
        if not connection_success:
            raise ConnectionError("Failed to connect to Gemini API.")
        logger.info("Gemini API connection successful.")
    except Exception as e:
        logger.exception(f"Failed to connect to Gemini API: {e}")
        raise ConnectionError(f"Failed to connect to Gemini API: {e}")

    # Initialize Google Cloud Storage client
    gcs_client = None
    if settings.gcs_bucket_name:
        try:
            gcs_client = storage.Client(project=settings.gcs_project_id)
            # Verify bucket access
            bucket = gcs_client.bucket(settings.gcs_bucket_name)
            if not bucket.exists():
                logger.warning(
                    f"GCS bucket {settings.gcs_bucket_name} does not exist. "
                    "It will be created on first write."
                )
            app.state.gcs_client = gcs_client
            app.state.gcs_bucket_name = settings.gcs_bucket_name
            logger.info("Google Cloud Storage client initialized successfully.")
        except Exception as e:
            logger.exception(f"Failed to initialize GCS client: {e}")
            # Don't raise - make GCS optional
            app.state.gcs_client = None
            app.state.gcs_bucket_name = None
    else:
        app.state.gcs_client = None
        app.state.gcs_bucket_name = None
        logger.info("GCS bucket name not configured, skipping GCS initialization.")

    logger.success("All resources initialized successfully.")

    yield  # This is where the application will run

    logger.info("Application shutdown: Closing resources...")

    # Close Redis connection pool
    try:
        if hasattr(app.state, "redis_client") and app.state.redis_client:
            await app.state.redis_client.close()
            logger.info("Redis connection pool closed.")
    except Exception as e:
        logger.error(f"Error closing Redis connection pool: {e}")

    logger.info("Application shutdown complete.")


# Create the FastAPI application.
app = FastAPI(
    title="Checkbox Analysis Service",
    description="Checkbox Analysis Service API for claim forms",
    version="1.0.0",
    lifespan=lifespan,
)


# Register the API routes.
app.include_router(api.router, prefix="/api/v1")

if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "main:app",
        host=settings.service_host,
        port=settings.service_port,
        reload=False,
    )

