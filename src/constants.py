CONFIG_FILE: str = "config.json"
DOCKER_NAMESPACE: str = "pdfix"
DOCKER_REPOSITORY: str = "pdf-accessibility-openai"
DOCKER_IMAGE: str = f"{DOCKER_NAMESPACE}/{DOCKER_REPOSITORY}"
MATH_ML_DESCRIPTION: str = "Presentation MathML alternative for Formula"
SUPPORTED_IMAGE_EXT: str = ".jpg .jpeg .png .bmp"

# Allowed OpenAI vision/chat models (CLI + Desktop config dropdown).
DEFAULT_OPENAI_MODEL: str = "gpt-4o-mini"
OPENAI_MODELS: tuple[str, ...] = (
    "chat-latest",
    "gpt-4.1",
    "gpt-4.1-mini",
    "gpt-4o",
    "gpt-4o-mini",
    "gpt-5",
    "gpt-5-mini",
    "gpt-5-nano",
    "gpt-5.2",
    "gpt-5.4-mini",
    "gpt-5.4-nano",
    "gpt-5.5",
    "gpt-5.6-luna",
    "gpt-5.6-sol",
    "gpt-5.6-terra",
    "gpt-6-astra",
    "o3",
)
SDK_ERROR_INVALID_PASSWORD: int = 34  # PDFix SDK error type of OpenDoc with a missing or wrong password
