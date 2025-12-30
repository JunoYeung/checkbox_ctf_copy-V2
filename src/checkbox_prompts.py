"""
Checkbox recognition prompt templates for Gemini API.
"""

CHECKBOX_SYSTEM_INSTRUCTION = """
You are an image analysis expert. Your task is to identify when the option is selected.
"""


def get_mutually_exclusive_prompt(option1_name: str, option2_name: str) -> str:
    """
    Generate prompt for mutually exclusive checkbox pairs (choose one only).
    
    Args:
        option1_name: Name of first option
        option2_name: Name of second option
    
    Returns:
        Prompt string for Gemini API
    """
    return f"""
Follow these instructions to determine the selected option:
1. Carefully examine both {option1_name} and {option2_name} images.
2. Identify which of the two images contains a selection mark. A selection mark can be a check (✓), a cross (X), or a sloped line (/).
3. Note that the selection mark may be located inside the checkbox, slightly outside the checkbox area, or larger than the checkbox.
4. Exactly one of the two options will be selected. You must identify which one.

The output should be a JSON with the following format:
{{
    "selected_option": "{option1_name}" or "{option2_name}"
}}
"""


def get_multi_select_prompt(option1_name: str, option2_name: str) -> str:
    """
    Generate prompt for multi-select checkbox pairs (allow both or none).
    
    Args:
        option1_name: Name of first option
        option2_name: Name of second option
    
    Returns:
        Prompt string for Gemini API
    """
    return f"""
Follow these instructions to determine the selection status:
1. Carefully examine both {option1_name} and {option2_name} images.
2. Identify which images contain a selection mark. A selection mark can be a check (✓), a cross (X), or a sloped line (/).
3. Analyze the results based on the following logic:
   - If ONLY {option1_name} has a mark → return "{option1_name}"
   - If ONLY {option2_name} has a mark → return "{option2_name}"
   - If BOTH images have marks → return "both"
   - If NEITHER image has a mark → return "none"

The output should be a JSON with the following format:
{{
    "selected_option": "{option1_name}", "{option2_name}", "both", or "none"
}}
"""

