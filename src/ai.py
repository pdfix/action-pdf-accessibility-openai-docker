import logging
from typing import Any

import httpx
from openai import (
    APIConnectionError,
    AuthenticationError,
    InternalServerError,
    NotFoundError,
    OpenAI,
    OpenAIError,
    PermissionDeniedError,
    RateLimitError,
)
from openai.types.chat.chat_completion import ChatCompletion, Choice

from exceptions import (
    OpenAIAuthenticationException,
    OpenAIGeneralException,
    OpenAIModelNotAvailableException,
    OpenAIRateLimitException,
    OpenAIServiceUnavailableException,
)
from logger import get_logger
from prompt import PromptCreator

logger: logging.Logger = get_logger("app_logger")


def openai_prompt_with_image(
    image: str, openai_key: str, model: str, lang: str, math_ml_version: str, prompt_creator: PromptCreator
) -> Choice:
    """
    Create a prompt for OpenAI, ask OpenAI, and wait for response.

    Args:
        image (str): Base64-encoded image string.
        openai_key (str): OpenAI API key.
        model (str): OpenAI model.
        lang (str): Language for the response.
        math_ml_version (str): MathML version for the response.
        prompt_creator (PromptCreator): Prompt creator for OpenAI.

    Returns:
        First (most probable) response from OpenAI.
    """
    formatted_prompt: str = prompt_creator.craft_prompt(lang, math_ml_version)
    content: list[dict[str, Any]] = [
        {"type": "text", "text": formatted_prompt},
        {"type": "image_url", "image_url": {"url": image}},
    ]
    return ask_openai(openai_key, model, content, 2048)


def openai_prompt_with_xml(
    xml_data: str, openai_key: str, model: str, lang: str, prompt_creator: PromptCreator
) -> Choice:
    """
    Create a prompt for OpenAI, ask OpenAI, and wait for response.

    Args:
        xml_data (str): String containing XML data (MathML representation of Formula).
        openai_key (str): OpenAI API key.
        model (str): OpenAI model.
        lang (str): Language for the response.
        prompt_creator (PromptCreator): Prompt creator for OpenAI.

    Returns:
        First (most probable) response from OpenAI.
    """
    formatted_prompt: str = prompt_creator.craft_prompt(lang, "")
    content: list[dict[str, Any]] = [
        {"type": "text", "text": formatted_prompt},
        {"type": "text", "text": f"```xml\n{xml_data}\n```"},
    ]
    # For XML each character is a token (prevent running out of tokens)
    return ask_openai(openai_key, model, content, 2000)


def ask_openai(openai_key: str, model: str, content: list[dict[str, Any]], max_tokens: int) -> Choice:
    """
    Send one user message to OpenAI Chat Completions and return the first answer.

    Args:
        openai_key (str): OpenAI API key.
        model (str): OpenAI model.
        content (list[dict[str, Any]]): Parts of the user message (text, image).
        max_tokens (int): Maximum number of tokens in the answer.

    Returns:
        First (most probable) response from OpenAI.
    """
    try:
        with OpenAI(api_key=openai_key, timeout=httpx.Timeout(None, connect=10, read=60, write=30)) as client:
            response: ChatCompletion = client.chat.completions.create(
                model=model,
                messages=[{"role": "user", "content": content}],  # type: ignore[misc, list-item]
                max_completion_tokens=max_tokens,
            )
    except AuthenticationError as e:
        raise OpenAIAuthenticationException(e.message)
    except (NotFoundError, PermissionDeniedError) as e:
        # Model does not exist any more, or the project of the key has no access to it
        raise OpenAIModelNotAvailableException(f"{model}: {e.message}")
    except RateLimitError as e:
        raise OpenAIRateLimitException(e.message)
    except (InternalServerError, APIConnectionError) as e:
        # Also timeouts and no connection to OpenAI
        raise OpenAIServiceUnavailableException(e.message)
    except OpenAIError as e:
        raise OpenAIGeneralException(str(e))

    first_choice: Choice = response.choices[0]
    logger.debug(f"PROMPT:\n{content[0]['text']}\nRESPONSE:\n{first_choice.message.content}")
    return first_choice
