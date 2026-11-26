import base64
from typing import Optional

from openai.types.chat.chat_completion import Choice
from tqdm import tqdm

from ai import openai_prompt_with_image
from exceptions import OpenAIInvalidMathmlException, OpenAINoTextException
from page_renderer import get_image_bytes
from prompt import PromptCreator
from utils import clean_mathml


def process_image(
    subcommand: str,
    openai_key: str,
    input_path: str,
    output_path: str,
    model: str,
    lang: str,
    mathml_version: str,
    prompt_creator: PromptCreator,
) -> None:
    """
    Generates OpenAI response from image into output file.

    Args:
        subcommand (str): The subcommand to run (e.g., "generate-alt-text", "generate-table-summary").
        openai_key (str): OpenAI API key.
        input_path (str): Path to the imagev file.
        output_path (str): Path to the output TXT or XML file.
        model (str): OpenAI model.
        lang (str): Language for the response.
        mathml_version (str): MathML version for the response.
        prompt_creator (PromptCreator): Prompt creator for OpenAI.
    """
    with tqdm(total=100) as progress_bar:
        progress_bar.set_description("Processing")

        image_data: bytes = get_image_bytes(input_path)

        progress_bar.update(10)

        base64_image: str = f"data:image/jpeg;base64,{base64.b64encode(image_data).decode('utf-8')}"
        response: Choice = openai_prompt_with_image(
            base64_image, openai_key, model, lang, mathml_version, prompt_creator
        )
        output: str = response.message.content.strip() if response.message.content else ""
        if not output:
            raise OpenAINoTextException(input_path)
        if subcommand == "generate-mathml":
            mathml: Optional[str] = clean_mathml(output)
            if mathml is None:
                raise OpenAIInvalidMathmlException(input_path)
            output = mathml

        with open(output_path, "w", encoding="utf-8") as output_file:
            output_file.write(output)

        progress_bar.n = 100
        progress_bar.set_description("Done")
        progress_bar.refresh()
