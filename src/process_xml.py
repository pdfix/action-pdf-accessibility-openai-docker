from openai.types.chat.chat_completion import Choice
from tqdm import tqdm

from ai import openai_prompt_with_xml
from exceptions import OpenAINoTextException
from prompt import PromptCreator


def process_xml(
    openai_key: str, input_path: str, output_path: str, model: str, lang: str, prompt_creator: PromptCreator
) -> None:
    """
    Processes a XML file by using it as question for OpenAI, and saving the result to an output file.

    Args:
        openai_key (str): OpenAI API key.
        input_path (str): Path to the input XML file.
        output_path (str): Path to the output TXT file.
        model (str): OpenAI model.
        lang (str): Language for the response.
        prompt_creator (PromptCreator): Prompt creator for OpenAI.
    """
    with tqdm(total=100) as progress_bar:
        progress_bar.set_description("Processing")

        with open(input_path, "r", encoding="utf-8") as file:
            xml_data: str = file.read()

        progress_bar.update(10)

        response: Choice = openai_prompt_with_xml(xml_data, openai_key, model, lang, prompt_creator)
        output: str = response.message.content.strip() if response.message.content else ""
        if not output:
            raise OpenAINoTextException(input_path)

        with open(output_path, "w", encoding="utf-8") as output_file:
            output_file.write(output)

        progress_bar.n = 100
        progress_bar.set_description("Done")
        progress_bar.refresh()
