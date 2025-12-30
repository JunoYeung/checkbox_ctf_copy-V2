import logging
import sys


from loguru import logger
from pathlib import Path


# Setup the name for each child logger. This is also used to create the log files and filter the logs for each file.
modules_config = {
    "checkbox.api": logging.INFO,
    "checkbox.pipeline": logging.INFO,
    "checkbox.utils": logging.INFO,
}

# Bind the module name to create child loggers.
# This dictionary will be imported by other files for logging.
logger_modules = {
    module_name: logger.bind(name=module_name) for module_name in modules_config
}


def setup_logging():
    """Setup the global logging configuration"""
    # Create the log directory at the same level as src, named logs.
    # Use relative path from the current file location to work in Docker.
    current_file = Path(__file__)
    # Go up from src/logging.py to project root, then create logs directory
    project_root = current_file.parent.parent
    log_dir = project_root / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)

    # Remove the default logger configuration. This will avoid duplicate logging in stderr.
    logger.remove()

    # Add the console output. Only the logs with a minimum level "SUCCESS" will be printed to the console.
    # Warning: The format contains the "extra[name]" field, records must come from loggers binding with the "name" field.
    logger.add(
        sys.stderr,
        format="{time:YYYY-MM-DD HH:mm:ss} - {extra[name]} - {level} - {message}",
        filter=lambda record: record["extra"].get("name", None) is not None,
        level="SUCCESS",
    )

    # Add stdout handler for lifespan logs (logs without module name, e.g., from main.py)
    logger.add(
        sys.stdout,
        format="{time:YYYY-MM-DD HH:mm:ss} - {level} - {message}",
        filter=lambda record: record["extra"].get("name", None) is None,
        level="INFO",
    )

    # Setup the logging for each module.
    for module_name, level in modules_config.items():
        parts = module_name.split(".")
        group = parts[0]
        sub_group = parts[1]
        file_name = sub_group

        # Grouping the logs by the module name.
        module_log_dir = log_dir / group / sub_group
        module_log_dir.mkdir(parents=True, exist_ok=True)

        # Create a module-specific filter function by using a closure.
        def custom_module_filter(module_name=module_name):
            def module_filter_func(record):
                return record["extra"].get("name", None) == module_name

            return module_filter_func

        logger.add(
            module_log_dir / f"{file_name}.log",
            rotation="00:00",
            retention="60 days",
            format="{time:YYYY-MM-DD HH:mm:ss} - {extra[name]} - {level} - {message}",
            filter=custom_module_filter(module_name),
            encoding="utf-8",
            enqueue=True,
            level=level,
        )

    # Do not change the following code. It is a standard practice to intercept the logs from the standard Python logging library and send them to loguru.
    class InterceptHandler(logging.Handler):
        def emit(self, record):
            try:
                level = logger.level(record.levelname).name
            except ValueError:
                level = record.levelno

            # This code segment is determining the correct source location of a log message when it passes through multiple layers of logging abstractions.
            # When a log message is sent through Python's standard logging system and then intercepted, the immediate call stack shows the logging module itself as the source.
            # This code traverses the call stack to find the first frame that's not part of the logging module, which represents the actual application code that originated the log message.
            frame, depth = logging.currentframe(), 2
            while frame.f_code.co_filename == logging.__file__:
                frame = frame.f_back
                depth += 1
            logger.opt(depth=depth, exception=record.exc_info).log(
                level, record.getMessage()
            )

    logging.basicConfig(handlers=[InterceptHandler()], level=0, force=True)

