import argparse
import json
import logging
import sys
import tempfile
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from PIL import Image

from constants import CONFIG_FILE, OPENAI_MODELS, SUPPORTED_IMAGE_EXT
from exceptions import (
    EC_ARG_GENERAL,
    MESSAGE_ARG_GENERAL,
    MESSAGE_ARG_OUTPUT_NOT_PDF_OR_TXT,
    MESSAGE_ARG_OUTPUT_NOT_PDF_OR_XML,
    ArgumentInputNotImageException,
    ArgumentInputNotPdfException,
    ArgumentInputNotXmlException,
    ArgumentOpenAIKeyException,
    ArgumentOutputExtensionException,
    ArgumentOutputFolderNotExistsException,
    ArgumentParamsException,
    ArgumentZoomException,
    ExpectedException,
    InvalidRegexOrTemplateException,
)
from image_update import DockerImageContainerUpdateChecker
from logger import get_logger
from params_parser import ParamsParser
from process_image import process_image
from process_pdf import process_pdf
from process_xml import process_xml
from prompt import PromptCreator
from utils import clean_mathml

DEFAULT_LANG: str = "English"
DEFAULT_MATHML_VERSION: str = "mathml-4"
MATHML_VERSIONS: tuple[str, ...] = ("mathml-1", "mathml-2", "mathml-3", "mathml-4")

logger: logging.Logger = get_logger("app_logger")


def set_arguments(
    parser: argparse.ArgumentParser, names: list, required_output: bool = True, file_type: str = "PDF or Image"
) -> None:
    """
    Set arguments for the parser based on the provided names and options.

    Args:
        parser (argparse.ArgumentParser): The argument parser to set arguments for.
        names (list): List of argument names to set.
        required_output (bool): Whether the output argument is required. Defaults to True.
        file_type (str): The type of file being processed. Defaults to "PDF or JSON".
    """
    for name in names:
        match name:
            case "input":
                parser.add_argument("--input", "-i", type=str, required=True, help=f"The input {file_type} file")
            case "key":
                parser.add_argument("--key", type=str, default="", nargs="?", help="PDFix license key")
            case "name":
                parser.add_argument("--name", type=str, default="", nargs="?", help="PDFix license name")
            case "output":
                parser.add_argument(
                    "--output", "-o", type=str, required=required_output, help=f"The output {file_type} file"
                )
            case "password":
                parser.add_argument(
                    "--password", type=str, default="", help="Password to open a password-protected PDF document."
                )
            case "params":
                parser.add_argument(
                    "--params",
                    type=str,
                    required=True,
                    help="Path to JSON file with parameters (OpenAI key, model, prompt, language and more).",
                )


def run_config_subcommand(args) -> None:
    get_pdfix_config(args.output)


def get_pdfix_config(path: str) -> None:
    """
    If Path is not provided, output content of config.
    If Path is provided, copy config to destination path.

    Args:
        path (string): Destination path for config.json file
    """
    config_path: Path = Path(__file__).parent.parent.joinpath(CONFIG_FILE).resolve()

    with open(config_path, "r", encoding="utf-8") as file:
        if path is None:
            print(file.read())
        else:
            with open(path, "w") as out:
                out.write(file.read())


# Allowed output extensions of each command and the message when the extension is not allowed
OUTPUT_EXTENSIONS: dict[str, tuple[tuple[str, ...], str]] = {
    "generate-alt-text": ((".pdf", ".txt"), MESSAGE_ARG_OUTPUT_NOT_PDF_OR_TXT),
    "generate-table-summary": ((".pdf", ".txt"), MESSAGE_ARG_OUTPUT_NOT_PDF_OR_TXT),
    "generate-mathml": ((".pdf", ".xml"), MESSAGE_ARG_OUTPUT_NOT_PDF_OR_XML),
}


def check_output_file(output_path: str, extensions: tuple[str, ...], message: str) -> str:
    """
    Check the output file extension and that its folder exists before any processing.

    Args:
        output_path (str): Path to the output file.
        extensions (tuple[str, ...]): Allowed lowercase extensions, for example (".pdf", ".txt").
        message (str): Error message when the extension is not allowed.

    Returns:
        Lowercase extension of the output file.
    """
    extension: str = Path(output_path).suffix.lower()
    if extension not in extensions:
        raise ArgumentOutputExtensionException(message)
    output_folder: Path = Path(output_path).resolve().parent
    if not output_folder.is_dir():
        raise ArgumentOutputFolderNotExistsException(output_folder.as_posix())
    return extension


def check_input_pdf(input_path: str) -> None:
    """
    Check that the input is an existing PDF file.

    Args:
        input_path (str): Path to the input PDF file.
    """
    path: Path = Path(input_path)
    if path.suffix.lower() != ".pdf" or not path.is_file():
        raise ArgumentInputNotPdfException(input_path)


def check_input_image(input_path: str) -> None:
    """
    Check that the input is an existing image file (JPG, JPEG, PNG or BMP).

    Args:
        input_path (str): Path to the input image file.
    """
    path: Path = Path(input_path)
    if path.suffix.lower() not in SUPPORTED_IMAGE_EXT.split() or not path.is_file():
        raise ArgumentInputNotImageException(input_path)
    try:
        with Image.open(path) as image:
            image.verify()
    except (OSError, SyntaxError, ValueError):
        # Pillow raises these for files that are not images or are damaged
        raise ArgumentInputNotImageException(input_path)


def check_input_xml(input_path: str) -> None:
    """
    Check that the input is an existing XML file with well-formed MathML (root element math).

    Args:
        input_path (str): Path to the input XML file.
    """
    path: Path = Path(input_path)
    if path.suffix.lower() != ".xml" or not path.is_file():
        raise ArgumentInputNotXmlException(input_path)
    try:
        text: str = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        raise ArgumentInputNotXmlException(input_path)
    # Also MathML that older versions saved with code fences or named entities (&lambda;)
    if clean_mathml(text) is None:
        raise ArgumentInputNotXmlException(input_path)


def read_params(params_path: str) -> dict[str, Any]:
    """
    Read the params JSON file into a dictionary of param name and value.

    Args:
        params_path (str): Path to params JSON file.

    Returns:
        Param values by name.
    """
    params_parser = ParamsParser(params_path, [])
    params_parser.parse()
    return params_parser.params


def check_regex_or_template(params: dict[str, Any], name: str) -> Any:
    """
    Selection of tags from params: regex text or template object.

    Args:
        params (dict[str, Any]): Params from the params JSON file.
        name (str): Param name, "tag_names".

    Returns:
        Regex (str) or template (dict).
    """
    try:
        value: Any = params[name]
    except KeyError:
        raise ArgumentParamsException(f"Missing parameter '{name}'.")
    if not isinstance(value, (str, dict)):
        raise InvalidRegexOrTemplateException()
    return value


def parse_text(params: dict[str, Any], name: str) -> str:
    """
    Text value from params, for example the prompt or the language.

    Args:
        params (dict[str, Any]): Params from the params JSON file.
        name (str): Param name.

    Returns:
        Value of the param as text.
    """
    try:
        return str(params[name])
    except KeyError:
        raise ArgumentParamsException(f"Missing parameter '{name}'.")


def check_model(params: dict[str, Any]) -> str:
    """
    OpenAI model from params.

    Args:
        params (dict[str, Any]): Params from the params JSON file.

    Returns:
        One of the supported OpenAI models.
    """
    model: str = parse_text(params, "model")
    if model not in OPENAI_MODELS:
        raise ArgumentParamsException(f"Parameter 'model' must be one of {', '.join(OPENAI_MODELS)}, not '{model}'.")
    return model


def check_mathml_version(params: dict[str, Any]) -> str:
    """
    MathML version from params.

    Args:
        params (dict[str, Any]): Params from the params JSON file.

    Returns:
        One of mathml-1 to mathml-4.
    """
    mathml_version: str = parse_text(params, "mathml_version")
    if mathml_version not in MATHML_VERSIONS:
        allowed: str = ", ".join(MATHML_VERSIONS)
        raise ArgumentParamsException(f"Parameter 'mathml_version' must be one of {allowed}, not '{mathml_version}'.")
    return mathml_version


def check_overwrite(params: dict[str, Any]) -> bool:
    """
    Whether already existing text is overwritten, from params.

    Args:
        params (dict[str, Any]): Params from the params JSON file.

    Returns:
        True to overwrite existing text.
    """
    try:
        value: Any = params["overwrite"]
    except KeyError:
        raise ArgumentParamsException("Missing parameter 'overwrite'.")
    # PDFix Desktop writes JSON true/false; text is accepted for params written by hand
    if isinstance(value, bool):
        return value
    if str(value).lower() in ("yes", "true", "t", "1"):
        return True
    if str(value).lower() in ("no", "false", "f", "0"):
        return False
    raise ArgumentParamsException(f"Parameter 'overwrite' must be true or false, not '{value}'.")


def check_tag_count(params: dict[str, Any]) -> int:
    """
    How many surrounding tags are sent to OpenAI as context, from params.

    Args:
        params (dict[str, Any]): Params from the params JSON file.

    Returns:
        Number of surrounding tags, 0 or more.
    """
    try:
        # PDFix Desktop writes the value as text ("2") or as number when the user changes it
        tag_count: int = int(params["tag_count"])
    except KeyError:
        raise ArgumentParamsException("Missing parameter 'tag_count'.")
    except (TypeError, ValueError):
        raise ArgumentParamsException(f"Parameter 'tag_count' must be a whole number, not '{params['tag_count']}'.")
    if tag_count < 0:
        raise ArgumentParamsException(f"Parameter 'tag_count' must be 0 or more, not '{tag_count}'.")
    return tag_count


def check_zoom(params: dict[str, Any]) -> float:
    """
    Zoom level for rendering tags into images, from params.

    Args:
        params (dict[str, Any]): Params from the params JSON file.

    Returns:
        Zoom level from 1.0 to 4.0.
    """
    try:
        # PDFix Desktop writes the value as text ("2.0") or as number when the user changes it
        zoom: float = float(params["zoom"])
    except KeyError:
        raise ArgumentParamsException("Missing parameter 'zoom'.")
    except (TypeError, ValueError):
        raise ArgumentParamsException(f"Parameter 'zoom' must be a number, not '{params['zoom']}'.")
    if zoom < 1.0 or zoom > 4.0:
        raise ArgumentZoomException()
    return zoom


def check_openai_key(params: dict[str, Any]) -> str:
    """
    OpenAI API key from params.

    Args:
        params (dict[str, Any]): Params from the params JSON file.

    Returns:
        OpenAI API key, not empty.
    """
    openai_key: str = parse_text(params, "openai_key")
    if not openai_key:
        raise ArgumentOpenAIKeyException()
    return openai_key


# @KA:action pdfix_generate_alternate_text_openai
# @KA:desc Writes alternate text for the Figure and Formula tags of a tagged PDF with OpenAI. The area of each tag is
# rendered into an image and sent to OpenAI with the prompt and the text of the surrounding tags; the answer is set as
# the alternate text (`Alt`) of the tag. The input file is not changed; the result is saved as the output file.
# @KA:context Use it when figures and formulas need alternate text for screen readers, for example to pass PDF/UA or
# WCAG checks. Check the texts afterwards: OpenAI can misread images. Runs in Docker on your computer and sends an image
# of every selected tag and the text around it to OpenAI over the internet, so it needs your OpenAI API key and OpenAI
# bills the requests to your OpenAI account.
# @KA:param input_pdf
# @KA:desc Tagged PDF document to process. It is only read, never changed. Only its Figure and Formula tags (see
# **Tags**) are sent to OpenAI.
# @KA:problem "Input file must be an existing PDF document." (error 14)
# @KA:solution The file shown in the message was not found or does not have the `.pdf` extension. Select an existing PDF
# file.
# @KA:problem "Failed to open PDF document." and the next log line shows "PDFix SDK error 30" (error 24)
# @KA:solution The file is not a valid PDF. Open and save it again in a PDF editor and run the action again.
# @KA:problem "PDF document has no tags." (error 26)
# @KA:solution The PDF is not tagged. Tag it first, for example with AutoTag, and run the action again.
# @KA:problem "PDF document is password-protected. Remove the password with another action first." (error 37)
# @KA:solution The PDF needs a password to open. Remove the password with another action or in a PDF editor and run the
# action again. From the command line, pass the password with `--password`.
# @KA:param output_pdf
# @KA:desc Where the PDF with alternate text is saved, a file with the `.pdf` extension. The folder must already exist;
# an existing file with the same name is overwritten. Both are checked before anything is sent to OpenAI.
# @KA:problem "Output file must be PDF document or TXT file." (error 17)
# @KA:solution Select an output file with the `.pdf` extension.
# @KA:problem "Output folder does not exist." (error 13)
# @KA:solution Create the folder shown in the message or select another output file.
# @KA:param openai_key
# @KA:desc Your OpenAI API key (create it at platform.openai.com). The action sends it only to OpenAI. OpenAI bills
# every request to the account of the key.
# @KA:problem "OpenAI API key is missing." (error 19)
# @KA:solution Enter your OpenAI API key in **OpenAI API Key**.
# @KA:problem "OpenAI API key failed to authenticate." (error 31)
# @KA:solution OpenAI does not accept the key: it is mistyped, revoked or belongs to a deleted project. Copy the key
# again from platform.openai.com.
# @KA:param model
# @KA:desc OpenAI model that writes the answer (default `gpt-4o-mini`, fast and cheap). Larger models such as `gpt-4.1`,
# `gpt-5` or `o3` are more accurate, mostly for complex figures and formulas, but slower and more expensive. The model
# must read images (all offered models do) and your OpenAI project must have access to it.
# @KA:problem "OpenAI model is not available for this OpenAI API key." (error 34)
# @KA:solution OpenAI refused the model: the project of your key has no access to it (OpenAI says "does not have access
# to model") or the model is no longer offered. Select another model, for example `gpt-4o-mini`, or allow the model in
# your OpenAI project settings.
# @KA:param prompt
# @KA:desc Instructions for OpenAI. Three presets: short alternate text (default), detailed, and one with keywords for
# search. You can edit the text; `{lang}` is replaced with **Language**. The text of the surrounding tags is always
# added after the prompt as JSON, so keep the last sentence that tells OpenAI about it.
# @KA:problem The alternate text is too short or too long.
# @KA:solution Select another preset in **Prompt** (detailed or short) or edit the prompt and run the action again with
# **Overwrite** on.
# @KA:param lang
# @KA:desc Language of the alternate text (default English). The language is put into the prompt in place of `{lang}`,
# together with its English name, for example `Slovak (Slovenčina)`.
# @KA:problem The alternate text is in another language.
# @KA:solution Select the language in **Language**. If you edited the prompt, keep `{lang}` in it.
# @KA:param overwrite
# @KA:desc When off (default), tags that already have alternate text keep it and are not sent to OpenAI. When on,
# alternate text is replaced.
# @KA:problem A tag kept its old result and the log says that it already exists.
# @KA:solution Turn **Overwrite** on to replace it.
# @KA:param tag_count
# @KA:desc How many neighbouring tags give OpenAI context, half before and half after the tag (default 2: one before,
# one after; 0: none). Their text (headings, paragraphs, captions, lists, tables, alternate text of figures) is added to
# the prompt, shortened to fit.
# @KA:param zoom
# @KA:desc Zoom level used to render the area of each tag into the image sent to OpenAI, from 1.0 to 4.0 (default 2.0).
# A higher zoom helps with small text and formulas but makes the images, and the OpenAI requests, larger.
# @KA:problem "Zoom level must be between 1.0 and 4.0." (error 18)
# @KA:solution Enter a zoom level from 1.0 to 4.0.
# @KA:param tag_names
# @KA:desc Which tags get alternate text: a regular expression of tag types (default `Figure|Formula`), or a template
# `tag_update` that selects tags by their properties. Tags inside a selected tag are not processed separately.
# @KA:problem "Missing or invalid parameters." (error 12)
# @KA:solution The parameters from PDFix Desktop could not be read, a setting is missing or has a wrong value; the rest
# of the message says which. Check the settings of the action, for example select the tags again, and run it again.
# @KA:problem "Invalid regex or template. Please check the usage and try again." (error 11)
# @KA:solution **Tags** is neither a regular expression nor a template. Enter a regular expression such as
# `Figure|Formula`.
# @KA:problem "Failed to load template file." and the next log line shows a PDFix SDK error (error 27)
# @KA:solution PDFix SDK cannot read the regular expression or template of **Tags**. Check it and run the action again.
# @KA:logic Errors of single tags
# @KA:desc An error of one tag (errors 23, 30, 35 or 36) is logged as a warning with the tag and page, the tag is not
# changed and the next tag is processed; at the end the log shows how many tags were not changed and the PDF is saved.
# Errors that would fail for every tag (31 key, 32 quota, 33 service, 34 model) stop the action and no PDF is saved.
# @KA:problem The log ends with "N tag(s) were not changed because of the errors above."
# @KA:solution Read the warnings above it; each names the tag, the page and the reason. Fix the reason and run the
# action again.
# @KA:problem "OpenAI returned no text." in a warning (error 36)
# @KA:solution OpenAI gave an empty answer for the tag, often for an empty or almost white area. Check that the tag
# contains visible content.
# @KA:problem A tag is skipped and the log says that the page number or the bounding box cannot be determined.
# @KA:solution The tag has no content on any page, so there is nothing to render. Check the tag in the Tags panel and
# fix or remove it.
# @KA:logic OpenAI requests
# @KA:desc Each request has 60 seconds for the answer; the OpenAI client repeats a failed request twice. The log shows
# the OpenAI message after the error.
# @KA:problem "You exceeded your current quota, please check your OpenAI plan and billing details." (error 32)
# @KA:solution Your OpenAI account has no credit left or sent too many requests in a short time. Check billing and
# limits at platform.openai.com, wait a moment and run the action again.
# @KA:problem "OpenAI service is temporarily unavailable. Please try again later." (error 33)
# @KA:solution OpenAI did not answer, or your computer cannot reach api.openai.com (no internet, proxy or firewall).
# Check the connection and run the action again later.
# @KA:problem "OpenAI service error occurred while processing the request." (error 30)
# @KA:solution OpenAI rejected the request; the rest of the message says why, for example that the prompt or image is
# not allowed. Change the prompt or the model and run the action again.
# @KA:logic PDFix license
# @KA:desc PDFix Desktop passes your PDFix license to the action automatically. Without a license the action runs in
# trial mode, which adds watermarks and may redact random content in the output PDF.
# @KA:problem The output PDF has watermarks or randomly redacted content.
# @KA:solution Trial mode is active. Activate your PDFix license in PDFix Desktop and run the action again.
# @KA:problem "Failed to authorize PDFix SDK account." and the next log line shows "PDFix SDK error 420" (error 22)
# @KA:solution The license name or key is not valid. Check the license in PDFix Desktop settings.
# @KA:problem "Failed to activate PDFix SDK account." and the next log line shows "PDFix SDK error 1205" (error 21)
# @KA:solution The license key is not valid. Check the license in PDFix Desktop settings.
# @KA:action pdfix_generate_alternate_text_from_image_to_text_openai
# @KA:desc Writes alternate text for an image with OpenAI and saves it in a TXT file.
# @KA:context PDFix Desktop runs it for a selected tag (for example Figure or Formula): the tag is rendered into an
# image, OpenAI describes it, and the text is set as the alternate text of the tag. Runs in Docker on your computer and
# sends the image to OpenAI over the internet, so it needs your OpenAI API key and OpenAI bills the requests to your
# OpenAI account.
# @KA:param input_jpg
# @KA:desc Image of the selected tag rendered by PDFix Desktop (JPG; the action also accepts JPEG, PNG and BMP).
# @KA:problem "Input file must be an existing image file (JPG, JPEG, PNG or BMP)." (error 15)
# @KA:solution The file shown in the message was not found, is not an image of a supported type or is damaged. Save it
# again as JPG or PNG.
# @KA:param output_txt
# @KA:desc Where the alternate text is saved, a file with the `.txt` extension. The folder must already exist; an
# existing file with the same name is overwritten. Both are checked before anything is sent to OpenAI.
# @KA:problem "Output file must be PDF document or TXT file." (error 17)
# @KA:solution Select an output file with the `.txt` extension.
# @KA:problem "Output folder does not exist." (error 13)
# @KA:solution Create the folder shown in the message or select another output file.
# @KA:problem "OpenAI returned no text." (error 36)
# @KA:solution OpenAI gave an empty answer, often for an empty or almost white image. Check that the tag contains
# visible content.
# @KA:param zoom
# @KA:desc Used by PDFix Desktop to render the selected tag into the image (default 2.0). A higher zoom gives OpenAI
# more detail of small content.
# @KA:param openai_key
# @KA:desc Your OpenAI API key (create it at platform.openai.com). The action sends it only to OpenAI. OpenAI bills
# every request to the account of the key.
# @KA:problem "OpenAI API key is missing." (error 19)
# @KA:solution Enter your OpenAI API key in **OpenAI API Key**.
# @KA:problem "OpenAI API key failed to authenticate." (error 31)
# @KA:solution OpenAI does not accept the key: it is mistyped, revoked or belongs to a deleted project. Copy the key
# again from platform.openai.com.
# @KA:param model
# @KA:desc OpenAI model that writes the answer (default `gpt-4o-mini`, fast and cheap). Larger models such as `gpt-4.1`,
# `gpt-5` or `o3` are more accurate, mostly for complex figures and formulas, but slower and more expensive. The model
# must read images (all offered models do) and your OpenAI project must have access to it.
# @KA:problem "OpenAI model is not available for this OpenAI API key." (error 34)
# @KA:solution OpenAI refused the model: the project of your key has no access to it (OpenAI says "does not have access
# to model") or the model is no longer offered. Select another model, for example `gpt-4o-mini`, or allow the model in
# your OpenAI project settings.
# @KA:param prompt
# @KA:desc Instructions for OpenAI. Three presets: short alternate text (default), detailed, and one with keywords for
# search. You can edit the text; `{lang}` is replaced with **Language**.
# @KA:param lang
# @KA:desc Language of the alternate text (default English). The language is put into the prompt in place of `{lang}`,
# together with its English name, for example `Slovak (Slovenčina)`.
# @KA:problem The alternate text is in another language.
# @KA:solution Select the language in **Language**. If you edited the prompt, keep `{lang}` in it.
# @KA:param overwrite
# @KA:desc Used by PDFix Desktop: when on, the existing result of the selected tag is replaced; when off (default), it
# is kept.
# @KA:logic OpenAI requests
# @KA:desc Each request has 60 seconds for the answer; the OpenAI client repeats a failed request twice. The log shows
# the OpenAI message after the error.
# @KA:problem "You exceeded your current quota, please check your OpenAI plan and billing details." (error 32)
# @KA:solution Your OpenAI account has no credit left or sent too many requests in a short time. Check billing and
# limits at platform.openai.com, wait a moment and run the action again.
# @KA:problem "OpenAI service is temporarily unavailable. Please try again later." (error 33)
# @KA:solution OpenAI did not answer, or your computer cannot reach api.openai.com (no internet, proxy or firewall).
# Check the connection and run the action again later.
# @KA:problem "OpenAI service error occurred while processing the request." (error 30)
# @KA:solution OpenAI rejected the request; the rest of the message says why, for example that the prompt or image is
# not allowed. Change the prompt or the model and run the action again.
# @KA:action pdfix_generate_alternate_text_from_xml_to_text_openai
# @KA:desc Writes alternate text for a formula from its MathML with OpenAI: the formula is said in words, the way a
# screen reader user should hear it, and saved in a TXT file.
# @KA:context PDFix Desktop runs it for a selected Formula tag that has MathML: it takes the first MathML associated
# file of the tag, and the text is set as the alternate text of the tag. Create the MathML first, for example with Set
# Formula MathML (OpenAI). Runs in Docker on your computer and sends the MathML to OpenAI over the internet, so it needs
# your OpenAI API key and OpenAI bills the requests to your OpenAI account.
# @KA:param input_xml
# @KA:desc XML file with MathML (the root element is `math`), taken by PDFix Desktop from the selected tag.
# @KA:problem "Input file must be an existing MathML XML file." (error 16)
# @KA:solution The file was not found, is not well-formed XML or its root element is not `math`. Check that the selected
# tag has a valid MathML associated file, or create it again.
# @KA:param output_txt
# @KA:desc Where the alternate text is saved, a file with the `.txt` extension. The folder must already exist; an
# existing file with the same name is overwritten. Both are checked before anything is sent to OpenAI.
# @KA:problem "Output file must be PDF document or TXT file." (error 17)
# @KA:solution Select an output file with the `.txt` extension.
# @KA:problem "Output folder does not exist." (error 13)
# @KA:solution Create the folder shown in the message or select another output file.
# @KA:problem "OpenAI returned no text." (error 36)
# @KA:solution OpenAI gave an empty answer. Run the action again or use another model.
# @KA:param openai_key
# @KA:desc Your OpenAI API key (create it at platform.openai.com). The action sends it only to OpenAI. OpenAI bills
# every request to the account of the key.
# @KA:problem "OpenAI API key is missing." (error 19)
# @KA:solution Enter your OpenAI API key in **OpenAI API Key**.
# @KA:problem "OpenAI API key failed to authenticate." (error 31)
# @KA:solution OpenAI does not accept the key: it is mistyped, revoked or belongs to a deleted project. Copy the key
# again from platform.openai.com.
# @KA:param model
# @KA:desc OpenAI model that writes the answer (default `gpt-4o-mini`, fast and cheap). Larger models such as `gpt-4.1`,
# `gpt-5` or `o3` are more accurate, mostly for complex figures and formulas, but slower and more expensive. The model
# must read images (all offered models do) and your OpenAI project must have access to it.
# @KA:problem "OpenAI model is not available for this OpenAI API key." (error 34)
# @KA:solution OpenAI refused the model: the project of your key has no access to it (OpenAI says "does not have access
# to model") or the model is no longer offered. Select another model, for example `gpt-4o-mini`, or allow the model in
# your OpenAI project settings.
# @KA:param prompt
# @KA:desc Instructions for OpenAI. Three presets: short spoken formula (default), detailed, and one with keywords for
# search. You can edit the text; `{lang}` is replaced with **Language**.
# @KA:param lang
# @KA:desc Language of the alternate text (default English). The language is put into the prompt in place of `{lang}`,
# together with its English name, for example `Slovak (Slovenčina)`.
# @KA:problem The alternate text is in another language.
# @KA:solution Select the language in **Language**. If you edited the prompt, keep `{lang}` in it.
# @KA:param overwrite
# @KA:desc Used by PDFix Desktop: when on, the existing result of the selected tag is replaced; when off (default), it
# is kept.
# @KA:logic OpenAI requests
# @KA:desc Each request has 60 seconds for the answer; the OpenAI client repeats a failed request twice. The log shows
# the OpenAI message after the error.
# @KA:problem "You exceeded your current quota, please check your OpenAI plan and billing details." (error 32)
# @KA:solution Your OpenAI account has no credit left or sent too many requests in a short time. Check billing and
# limits at platform.openai.com, wait a moment and run the action again.
# @KA:problem "OpenAI service is temporarily unavailable. Please try again later." (error 33)
# @KA:solution OpenAI did not answer, or your computer cannot reach api.openai.com (no internet, proxy or firewall).
# Check the connection and run the action again later.
# @KA:problem "OpenAI service error occurred while processing the request." (error 30)
# @KA:solution OpenAI rejected the request; the rest of the message says why, for example that the prompt or image is
# not allowed. Change the prompt or the model and run the action again.
# @KA:action pdfix_generate_table_summary_openai
# @KA:desc Writes a summary for the Table tags of a tagged PDF with OpenAI. The area of each table is rendered into an
# image and sent to OpenAI with the prompt and the text of the surrounding tags; the answer is saved in the `Summary`
# attribute of the table (attribute owner `Table`). The input file is not changed; the result is saved as the output
# file.
# @KA:context Use it when complex tables need a summary that tells screen reader users what the table is about and how
# it is organized before they read the cells. Runs in Docker on your computer and sends an image of every selected table
# and the text around it to OpenAI over the internet, so it needs your OpenAI API key and OpenAI bills the requests to
# your OpenAI account.
# @KA:param input_pdf
# @KA:desc Tagged PDF document to process. It is only read, never changed. Only its Table tags (see **Tags**) are sent
# to OpenAI.
# @KA:problem "Input file must be an existing PDF document." (error 14)
# @KA:solution The file shown in the message was not found or does not have the `.pdf` extension. Select an existing PDF
# file.
# @KA:problem "Failed to open PDF document." and the next log line shows "PDFix SDK error 30" (error 24)
# @KA:solution The file is not a valid PDF. Open and save it again in a PDF editor and run the action again.
# @KA:problem "PDF document has no tags." (error 26)
# @KA:solution The PDF is not tagged. Tag it first, for example with AutoTag, and run the action again.
# @KA:problem "PDF document is password-protected. Remove the password with another action first." (error 37)
# @KA:solution The PDF needs a password to open. Remove the password with another action or in a PDF editor and run the
# action again. From the command line, pass the password with `--password`.
# @KA:param output_pdf
# @KA:desc Where the PDF with table summaries is saved, a file with the `.pdf` extension. The folder must already exist;
# an existing file with the same name is overwritten. Both are checked before anything is sent to OpenAI.
# @KA:problem "Output file must be PDF document or TXT file." (error 17)
# @KA:solution Select an output file with the `.pdf` extension.
# @KA:problem "Output folder does not exist." (error 13)
# @KA:solution Create the folder shown in the message or select another output file.
# @KA:param openai_key
# @KA:desc Your OpenAI API key (create it at platform.openai.com). The action sends it only to OpenAI. OpenAI bills
# every request to the account of the key.
# @KA:problem "OpenAI API key is missing." (error 19)
# @KA:solution Enter your OpenAI API key in **OpenAI API Key**.
# @KA:problem "OpenAI API key failed to authenticate." (error 31)
# @KA:solution OpenAI does not accept the key: it is mistyped, revoked or belongs to a deleted project. Copy the key
# again from platform.openai.com.
# @KA:param model
# @KA:desc OpenAI model that writes the answer (default `gpt-4o-mini`, fast and cheap). Larger models such as `gpt-4.1`,
# `gpt-5` or `o3` are more accurate, mostly for complex figures and formulas, but slower and more expensive. The model
# must read images (all offered models do) and your OpenAI project must have access to it.
# @KA:problem "OpenAI model is not available for this OpenAI API key." (error 34)
# @KA:solution OpenAI refused the model: the project of your key has no access to it (OpenAI says "does not have access
# to model") or the model is no longer offered. Select another model, for example `gpt-4o-mini`, or allow the model in
# your OpenAI project settings.
# @KA:param prompt
# @KA:desc Instructions for OpenAI. Three presets: short summary (default), detailed, and one with keywords for search.
# You can edit the text; `{lang}` is replaced with **Language**. The text of the surrounding tags is always added after
# the prompt as JSON, so keep the last sentence that tells OpenAI about it.
# @KA:problem The summary repeats the cells instead of summarizing the table.
# @KA:solution Select the first preset in **Prompt**, or edit the prompt and ask for fewer details, then run the action
# again with **Overwrite** on.
# @KA:param lang
# @KA:desc Language of the table summary (default English). The language is put into the prompt in place of `{lang}`,
# together with its English name, for example `Slovak (Slovenčina)`.
# @KA:problem The table summary is in another language.
# @KA:solution Select the language in **Language**. If you edited the prompt, keep `{lang}` in it.
# @KA:param overwrite
# @KA:desc When off (default), tags that already have a table summary keep it and are not sent to OpenAI. When on, a
# table summary is replaced.
# @KA:problem A tag kept its old result and the log says that it already exists.
# @KA:solution Turn **Overwrite** on to replace it.
# @KA:param tag_count
# @KA:desc How many neighbouring tags give OpenAI context, half before and half after the tag (default 2: one before,
# one after; 0: none). Their text (headings, paragraphs, captions, lists, tables, alternate text of figures) is added to
# the prompt, shortened to fit.
# @KA:param zoom
# @KA:desc Zoom level used to render the area of each tag into the image sent to OpenAI, from 1.0 to 4.0 (default 2.0).
# A higher zoom helps with small text and formulas but makes the images, and the OpenAI requests, larger.
# @KA:problem "Zoom level must be between 1.0 and 4.0." (error 18)
# @KA:solution Enter a zoom level from 1.0 to 4.0.
# @KA:param tag_names
# @KA:desc Which tags get a table summary: a regular expression of tag types (default `Table`), or a template
# `tag_update` that selects tags by their properties. Tags inside a selected tag are not processed separately.
# @KA:problem "Missing or invalid parameters." (error 12)
# @KA:solution The parameters from PDFix Desktop could not be read, a setting is missing or has a wrong value; the rest
# of the message says which. Check the settings of the action, for example select the tags again, and run it again.
# @KA:problem "Invalid regex or template. Please check the usage and try again." (error 11)
# @KA:solution **Tags** is neither a regular expression nor a template. Enter a regular expression such as `Table`.
# @KA:problem "Failed to load template file." and the next log line shows a PDFix SDK error (error 27)
# @KA:solution PDFix SDK cannot read the regular expression or template of **Tags**. Check it and run the action again.
# @KA:logic Errors of single tags
# @KA:desc An error of one tag (errors 23, 30, 35 or 36) is logged as a warning with the tag and page, the tag is not
# changed and the next tag is processed; at the end the log shows how many tags were not changed and the PDF is saved.
# Errors that would fail for every tag (31 key, 32 quota, 33 service, 34 model) stop the action and no PDF is saved.
# @KA:problem The log ends with "N tag(s) were not changed because of the errors above."
# @KA:solution Read the warnings above it; each names the tag, the page and the reason. Fix the reason and run the
# action again.
# @KA:problem "OpenAI returned no text." in a warning (error 36)
# @KA:solution OpenAI gave an empty answer for the tag, often for an empty or almost white area. Check that the tag
# contains visible content.
# @KA:problem A tag is skipped and the log says that the page number or the bounding box cannot be determined.
# @KA:solution The tag has no content on any page, so there is nothing to render. Check the tag in the Tags panel and
# fix or remove it.
# @KA:logic OpenAI requests
# @KA:desc Each request has 60 seconds for the answer; the OpenAI client repeats a failed request twice. The log shows
# the OpenAI message after the error.
# @KA:problem "You exceeded your current quota, please check your OpenAI plan and billing details." (error 32)
# @KA:solution Your OpenAI account has no credit left or sent too many requests in a short time. Check billing and
# limits at platform.openai.com, wait a moment and run the action again.
# @KA:problem "OpenAI service is temporarily unavailable. Please try again later." (error 33)
# @KA:solution OpenAI did not answer, or your computer cannot reach api.openai.com (no internet, proxy or firewall).
# Check the connection and run the action again later.
# @KA:problem "OpenAI service error occurred while processing the request." (error 30)
# @KA:solution OpenAI rejected the request; the rest of the message says why, for example that the prompt or image is
# not allowed. Change the prompt or the model and run the action again.
# @KA:logic PDFix license
# @KA:desc PDFix Desktop passes your PDFix license to the action automatically. Without a license the action runs in
# trial mode, which adds watermarks and may redact random content in the output PDF.
# @KA:problem The output PDF has watermarks or randomly redacted content.
# @KA:solution Trial mode is active. Activate your PDFix license in PDFix Desktop and run the action again.
# @KA:problem "Failed to authorize PDFix SDK account." and the next log line shows "PDFix SDK error 420" (error 22)
# @KA:solution The license name or key is not valid. Check the license in PDFix Desktop settings.
# @KA:problem "Failed to activate PDFix SDK account." and the next log line shows "PDFix SDK error 1205" (error 21)
# @KA:solution The license key is not valid. Check the license in PDFix Desktop settings.
# @KA:action pdfix_generate_table_summary_from_image_to_text_openai
# @KA:desc Writes a summary of a table in an image with OpenAI and saves it in a TXT file.
# @KA:context PDFix Desktop runs it for a selected Table tag: the table is rendered into an image, OpenAI summarizes it,
# and the text is saved in the `Summary` attribute of the table. Runs in Docker on your computer and sends the image to
# OpenAI over the internet, so it needs your OpenAI API key and OpenAI bills the requests to your OpenAI account.
# @KA:param input_jpg
# @KA:desc Image of the selected tag rendered by PDFix Desktop (JPG; the action also accepts JPEG, PNG and BMP).
# @KA:problem "Input file must be an existing image file (JPG, JPEG, PNG or BMP)." (error 15)
# @KA:solution The file shown in the message was not found, is not an image of a supported type or is damaged. Save it
# again as JPG or PNG.
# @KA:param output_txt
# @KA:desc Where the table summary is saved, a file with the `.txt` extension. The folder must already exist; an
# existing file with the same name is overwritten. Both are checked before anything is sent to OpenAI.
# @KA:problem "Output file must be PDF document or TXT file." (error 17)
# @KA:solution Select an output file with the `.txt` extension.
# @KA:problem "Output folder does not exist." (error 13)
# @KA:solution Create the folder shown in the message or select another output file.
# @KA:problem "OpenAI returned no text." (error 36)
# @KA:solution OpenAI gave an empty answer, often for an empty or almost white image. Check that the tag contains the
# table.
# @KA:param zoom
# @KA:desc Used by PDFix Desktop to render the selected tag into the image (default 2.0). A higher zoom gives OpenAI
# more detail of small content.
# @KA:param openai_key
# @KA:desc Your OpenAI API key (create it at platform.openai.com). The action sends it only to OpenAI. OpenAI bills
# every request to the account of the key.
# @KA:problem "OpenAI API key is missing." (error 19)
# @KA:solution Enter your OpenAI API key in **OpenAI API Key**.
# @KA:problem "OpenAI API key failed to authenticate." (error 31)
# @KA:solution OpenAI does not accept the key: it is mistyped, revoked or belongs to a deleted project. Copy the key
# again from platform.openai.com.
# @KA:param model
# @KA:desc OpenAI model that writes the answer (default `gpt-4o-mini`, fast and cheap). Larger models such as `gpt-4.1`,
# `gpt-5` or `o3` are more accurate, mostly for complex figures and formulas, but slower and more expensive. The model
# must read images (all offered models do) and your OpenAI project must have access to it.
# @KA:problem "OpenAI model is not available for this OpenAI API key." (error 34)
# @KA:solution OpenAI refused the model: the project of your key has no access to it (OpenAI says "does not have access
# to model") or the model is no longer offered. Select another model, for example `gpt-4o-mini`, or allow the model in
# your OpenAI project settings.
# @KA:param prompt
# @KA:desc Instructions for OpenAI. Three presets: short summary (default), detailed, and one with keywords for search.
# You can edit the text; `{lang}` is replaced with **Language**.
# @KA:param lang
# @KA:desc Language of the table summary (default English). The language is put into the prompt in place of `{lang}`,
# together with its English name, for example `Slovak (Slovenčina)`.
# @KA:problem The table summary is in another language.
# @KA:solution Select the language in **Language**. If you edited the prompt, keep `{lang}` in it.
# @KA:param overwrite
# @KA:desc Used by PDFix Desktop: when on, the existing result of the selected tag is replaced; when off (default), it
# is kept.
# @KA:logic OpenAI requests
# @KA:desc Each request has 60 seconds for the answer; the OpenAI client repeats a failed request twice. The log shows
# the OpenAI message after the error.
# @KA:problem "You exceeded your current quota, please check your OpenAI plan and billing details." (error 32)
# @KA:solution Your OpenAI account has no credit left or sent too many requests in a short time. Check billing and
# limits at platform.openai.com, wait a moment and run the action again.
# @KA:problem "OpenAI service is temporarily unavailable. Please try again later." (error 33)
# @KA:solution OpenAI did not answer, or your computer cannot reach api.openai.com (no internet, proxy or firewall).
# Check the connection and run the action again later.
# @KA:problem "OpenAI service error occurred while processing the request." (error 30)
# @KA:solution OpenAI rejected the request; the rest of the message says why, for example that the prompt or image is
# not allowed. Change the prompt or the model and run the action again.
# @KA:action pdfix_generate_formula_mathml_openai
# @KA:desc Writes MathML for the Formula tags of a tagged PDF with OpenAI. The area of each tag is rendered into an
# image and sent to OpenAI; the checked MathML is attached to the tag as an associated file. The input file is not
# changed; the result is saved as the output file.
# @KA:context Use it on a tagged PDF whose Formula tags need MathML, for example for PDF/UA-2 or for assistive
# technology that reads MathML. Check the MathML afterwards: OpenAI can misread formulas. Runs in Docker on your
# computer and sends an image of every selected formula and the text around it to OpenAI over the internet, so it needs
# your OpenAI API key and OpenAI bills the requests to your OpenAI account.
# @KA:param input_pdf
# @KA:desc Tagged PDF document to process. It is only read, never changed. Only its Formula tags (see **Tags**) are sent
# to OpenAI.
# @KA:problem "Input file must be an existing PDF document." (error 14)
# @KA:solution The file shown in the message was not found or does not have the `.pdf` extension. Select an existing PDF
# file.
# @KA:problem "Failed to open PDF document." and the next log line shows "PDFix SDK error 30" (error 24)
# @KA:solution The file is not a valid PDF. Open and save it again in a PDF editor and run the action again.
# @KA:problem "PDF document has no tags." (error 26)
# @KA:solution The PDF is not tagged. Tag it first, for example with AutoTag, and run the action again.
# @KA:problem "PDF document is password-protected. Remove the password with another action first." (error 37)
# @KA:solution The PDF needs a password to open. Remove the password with another action or in a PDF editor and run the
# action again. From the command line, pass the password with `--password`.
# @KA:param output_pdf
# @KA:desc Where the PDF with MathML is saved, a file with the `.pdf` extension. The folder must already exist; an
# existing file with the same name is overwritten. Both are checked before anything is sent to OpenAI.
# @KA:problem "Output file must be PDF document or XML file." (error 17)
# @KA:solution Select an output file with the `.pdf` extension.
# @KA:problem "Output folder does not exist." (error 13)
# @KA:solution Create the folder shown in the message or select another output file.
# @KA:param openai_key
# @KA:desc Your OpenAI API key (create it at platform.openai.com). The action sends it only to OpenAI. OpenAI bills
# every request to the account of the key.
# @KA:problem "OpenAI API key is missing." (error 19)
# @KA:solution Enter your OpenAI API key in **OpenAI API Key**.
# @KA:problem "OpenAI API key failed to authenticate." (error 31)
# @KA:solution OpenAI does not accept the key: it is mistyped, revoked or belongs to a deleted project. Copy the key
# again from platform.openai.com.
# @KA:param model
# @KA:desc OpenAI model that writes the answer (default `gpt-4o-mini`, fast and cheap). Larger models such as `gpt-4.1`,
# `gpt-5` or `o3` are more accurate, mostly for complex figures and formulas, but slower and more expensive. The model
# must read images (all offered models do) and your OpenAI project must have access to it.
# @KA:problem "OpenAI model is not available for this OpenAI API key." (error 34)
# @KA:solution OpenAI refused the model: the project of your key has no access to it (OpenAI says "does not have access
# to model") or the model is no longer offered. Select another model, for example `gpt-4o-mini`, or allow the model in
# your OpenAI project settings.
# @KA:param prompt
# @KA:desc Instructions for OpenAI. Three presets: MathML that matches the formula (default), MathML with explicit
# structure (`mrow`, `mfrac`, `msub`, ...), and MathML for software with invisible operators. You can edit the text;
# `{math_ml_version}` is replaced with **MathML Version**. The text of the surrounding tags is always added after the
# prompt as JSON, so keep the last sentence that tells OpenAI about it.
# @KA:param mathml_version
# @KA:desc MathML version asked from OpenAI, `mathml-1` to `mathml-4` (default `mathml-4`). It is also the name of the
# associated file, for example `mathml-4.xml`, so a tag can have MathML of several versions.
# @KA:param overwrite
# @KA:desc When off (default), tags that already have MathML of the selected version keep it and are not sent to OpenAI.
# When on, MathML of the selected version is replaced.
# @KA:problem A tag kept its old result and the log says that it already exists.
# @KA:solution Turn **Overwrite** on to replace it.
# @KA:param tag_count
# @KA:desc How many neighbouring tags give OpenAI context, half before and half after the tag (default 2: one before,
# one after; 0: none). Their text (headings, paragraphs, captions, lists, tables, alternate text of figures) is added to
# the prompt, shortened to fit.
# @KA:param zoom
# @KA:desc Zoom level used to render the area of each tag into the image sent to OpenAI, from 1.0 to 4.0 (default 2.0).
# A higher zoom helps with small text and formulas but makes the images, and the OpenAI requests, larger.
# @KA:problem "Zoom level must be between 1.0 and 4.0." (error 18)
# @KA:solution Enter a zoom level from 1.0 to 4.0.
# @KA:param tag_names
# @KA:desc Which tags get MathML: a regular expression of tag types (default `Formula`), or a template `tag_update` that
# selects tags by their properties. Tags inside a selected tag are not processed separately.
# @KA:problem "Missing or invalid parameters." (error 12)
# @KA:solution The parameters from PDFix Desktop could not be read, a setting is missing or has a wrong value; the rest
# of the message says which. Check the settings of the action, for example select the tags again, and run it again.
# @KA:problem "Invalid regex or template. Please check the usage and try again." (error 11)
# @KA:solution **Tags** is neither a regular expression nor a template. Enter a regular expression such as `Formula`.
# @KA:problem "Failed to load template file." and the next log line shows a PDFix SDK error (error 27)
# @KA:solution PDFix SDK cannot read the regular expression or template of **Tags**. Check it and run the action again.
# @KA:logic MathML associated file
# @KA:desc The MathML is attached like PDFix Desktop does: file `mathml-<n>.xml`, description "Presentation MathML
# alternative for Formula", AFRelationship `Supplement`, type `application/mathml+xml`, as the first associated file of
# the tag. With **Overwrite** on, the old MathML of the same version is removed only when OpenAI returned valid MathML.
# @KA:logic MathML check
# @KA:desc The answer of OpenAI is cleaned before it is saved: markdown code fences and text around the `math` element
# are removed, named entities such as `&lambda;` are replaced with their characters and the MathML namespace is added.
# The formula is wrapped in `semantics` with the annotation "Generated by OpenAI". An answer without well-formed MathML
# is not saved.
# @KA:problem "OpenAI did not return valid MathML." (error 35)
# @KA:solution OpenAI wrote broken MathML or no formula, mostly for complex or unclear formulas. Run the action again,
# use a larger model (for example `gpt-4.1`) or a higher zoom, or write the MathML manually.
# @KA:problem The MathML does not match the formula.
# @KA:solution OpenAI makes mistakes with complex, small or handwritten formulas. Use a larger model or a higher zoom,
# and check and correct the MathML.
# @KA:logic Errors of single tags
# @KA:desc An error of one tag (errors 23, 30, 35 or 36) is logged as a warning with the tag and page, the tag is not
# changed and the next tag is processed; at the end the log shows how many tags were not changed and the PDF is saved.
# Errors that would fail for every tag (31 key, 32 quota, 33 service, 34 model) stop the action and no PDF is saved.
# @KA:problem The log ends with "N tag(s) were not changed because of the errors above."
# @KA:solution Read the warnings above it; each names the tag, the page and the reason. Fix the reason and run the
# action again.
# @KA:problem "OpenAI returned no text." in a warning (error 36)
# @KA:solution OpenAI gave an empty answer for the tag, often for an empty or almost white area. Check that the tag
# contains visible content.
# @KA:problem A tag is skipped and the log says that the page number or the bounding box cannot be determined.
# @KA:solution The tag has no content on any page, so there is nothing to render. Check the tag in the Tags panel and
# fix or remove it.
# @KA:logic OpenAI requests
# @KA:desc Each request has 60 seconds for the answer; the OpenAI client repeats a failed request twice. The log shows
# the OpenAI message after the error.
# @KA:problem "You exceeded your current quota, please check your OpenAI plan and billing details." (error 32)
# @KA:solution Your OpenAI account has no credit left or sent too many requests in a short time. Check billing and
# limits at platform.openai.com, wait a moment and run the action again.
# @KA:problem "OpenAI service is temporarily unavailable. Please try again later." (error 33)
# @KA:solution OpenAI did not answer, or your computer cannot reach api.openai.com (no internet, proxy or firewall).
# Check the connection and run the action again later.
# @KA:problem "OpenAI service error occurred while processing the request." (error 30)
# @KA:solution OpenAI rejected the request; the rest of the message says why, for example that the prompt or image is
# not allowed. Change the prompt or the model and run the action again.
# @KA:logic PDFix license
# @KA:desc PDFix Desktop passes your PDFix license to the action automatically. Without a license the action runs in
# trial mode, which adds watermarks and may redact random content in the output PDF.
# @KA:problem The output PDF has watermarks or randomly redacted content.
# @KA:solution Trial mode is active. Activate your PDFix license in PDFix Desktop and run the action again.
# @KA:problem "Failed to authorize PDFix SDK account." and the next log line shows "PDFix SDK error 420" (error 22)
# @KA:solution The license name or key is not valid. Check the license in PDFix Desktop settings.
# @KA:problem "Failed to activate PDFix SDK account." and the next log line shows "PDFix SDK error 1205" (error 21)
# @KA:solution The license key is not valid. Check the license in PDFix Desktop settings.
# @KA:action pdfix_generate_formula_mathml_from_image_to_xml_openai
# @KA:desc Writes MathML for the formula in an image with OpenAI and saves it in an XML file.
# @KA:context PDFix Desktop runs it for a selected Formula tag: the tag is rendered into an image, OpenAI writes the
# MathML, and it is attached to the tag as an associated file. Runs in Docker on your computer and sends the image to
# OpenAI over the internet, so it needs your OpenAI API key and OpenAI bills the requests to your OpenAI account.
# @KA:param input_jpg
# @KA:desc Image of the selected tag rendered by PDFix Desktop (JPG; the action also accepts JPEG, PNG and BMP).
# @KA:problem "Input file must be an existing image file (JPG, JPEG, PNG or BMP)." (error 15)
# @KA:solution The file shown in the message was not found, is not an image of a supported type or is damaged. Save it
# again as JPG or PNG.
# @KA:param output_xml
# @KA:desc Where the MathML is saved, a file with the `.xml` extension. The folder must already exist; an existing file
# with the same name is overwritten. Both are checked before anything is sent to OpenAI.
# @KA:problem "Output file must be PDF document or XML file." (error 17)
# @KA:solution Select an output file with the `.xml` extension.
# @KA:problem "Output folder does not exist." (error 13)
# @KA:solution Create the folder shown in the message or select another output file.
# @KA:problem "OpenAI returned no text." (error 36)
# @KA:solution OpenAI gave an empty answer, often for an empty or almost white image. Check that the tag contains the
# formula.
# @KA:param zoom
# @KA:desc Used by PDFix Desktop to render the selected tag into the image (default 2.0). A higher zoom gives OpenAI
# more detail of small content.
# @KA:param openai_key
# @KA:desc Your OpenAI API key (create it at platform.openai.com). The action sends it only to OpenAI. OpenAI bills
# every request to the account of the key.
# @KA:problem "OpenAI API key is missing." (error 19)
# @KA:solution Enter your OpenAI API key in **OpenAI API Key**.
# @KA:problem "OpenAI API key failed to authenticate." (error 31)
# @KA:solution OpenAI does not accept the key: it is mistyped, revoked or belongs to a deleted project. Copy the key
# again from platform.openai.com.
# @KA:param model
# @KA:desc OpenAI model that writes the answer (default `gpt-4o-mini`, fast and cheap). Larger models such as `gpt-4.1`,
# `gpt-5` or `o3` are more accurate, mostly for complex figures and formulas, but slower and more expensive. The model
# must read images (all offered models do) and your OpenAI project must have access to it.
# @KA:problem "OpenAI model is not available for this OpenAI API key." (error 34)
# @KA:solution OpenAI refused the model: the project of your key has no access to it (OpenAI says "does not have access
# to model") or the model is no longer offered. Select another model, for example `gpt-4o-mini`, or allow the model in
# your OpenAI project settings.
# @KA:param prompt
# @KA:desc Instructions for OpenAI. Three presets: MathML that matches the formula (default), MathML with explicit
# structure (`mrow`, `mfrac`, `msub`, ...), and MathML for software with invisible operators. You can edit the text;
# `{math_ml_version}` is replaced with **MathML Version**.
# @KA:param mathml_version
# @KA:desc MathML version asked from OpenAI, `mathml-1` to `mathml-4` (default `mathml-4`). It is also the name of the
# associated file, for example `mathml-4.xml`, so a tag can have MathML of several versions.
# @KA:param overwrite
# @KA:desc Used by PDFix Desktop: when on, the existing result of the selected tag is replaced; when off (default), it
# is kept.
# @KA:logic MathML check
# @KA:desc The answer of OpenAI is cleaned before it is saved: markdown code fences and text around the `math` element
# are removed, named entities such as `&lambda;` are replaced with their characters and the MathML namespace is added.
# The formula is wrapped in `semantics` with the annotation "Generated by OpenAI". An answer without well-formed MathML
# is not saved.
# @KA:problem "OpenAI did not return valid MathML." (error 35)
# @KA:solution OpenAI wrote broken MathML or no formula, mostly for complex or unclear formulas. Run the action again,
# use a larger model (for example `gpt-4.1`) or a higher zoom, or write the MathML manually.
# @KA:problem The MathML does not match the formula.
# @KA:solution OpenAI makes mistakes with complex, small or handwritten formulas. Use a larger model or a higher zoom,
# and check and correct the MathML.
# @KA:logic OpenAI requests
# @KA:desc Each request has 60 seconds for the answer; the OpenAI client repeats a failed request twice. The log shows
# the OpenAI message after the error.
# @KA:problem "You exceeded your current quota, please check your OpenAI plan and billing details." (error 32)
# @KA:solution Your OpenAI account has no credit left or sent too many requests in a short time. Check billing and
# limits at platform.openai.com, wait a moment and run the action again.
# @KA:problem "OpenAI service is temporarily unavailable. Please try again later." (error 33)
# @KA:solution OpenAI did not answer, or your computer cannot reach api.openai.com (no internet, proxy or firewall).
# Check the connection and run the action again later.
# @KA:problem "OpenAI service error occurred while processing the request." (error 30)
# @KA:solution OpenAI rejected the request; the rest of the message says why, for example that the prompt or image is
# not allowed. Change the prompt or the model and run the action again.
def run_subcommand(args) -> None:
    # Check order as in other actions: output extension, output folder, input, params, then keys
    extensions, message = OUTPUT_EXTENSIONS[args.command]
    output_extension: str = check_output_file(args.output, extensions, message)
    is_xml_input: bool = False
    if output_extension == ".pdf":
        check_input_pdf(args.input)
    elif args.command == "generate-alt-text" and Path(args.input).suffix.lower() == ".xml":
        check_input_xml(args.input)
        is_xml_input = True
    else:
        check_input_image(args.input)

    params: dict[str, Any] = read_params(args.params)
    tag_names: Any = check_regex_or_template(params, "tag_names") if output_extension == ".pdf" else ""
    model: str = check_model(params)
    prompt_creator: PromptCreator = PromptCreator(parse_text(params, "prompt"), args.command, is_xml_input)
    lang: str = DEFAULT_LANG if args.command == "generate-mathml" else parse_text(params, "lang")
    mathml_version: str = check_mathml_version(params) if args.command == "generate-mathml" else DEFAULT_MATHML_VERSION
    openai_key: str = check_openai_key(params)

    if output_extension != ".pdf":
        if is_xml_input:
            process_xml(openai_key, args.input, args.output, model, lang, prompt_creator)
        else:
            process_image(
                args.command, openai_key, args.input, args.output, model, lang, mathml_version, prompt_creator
            )
        return

    overwrite: bool = check_overwrite(params)
    tag_count: int = check_tag_count(params)
    zoom: float = check_zoom(params)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", suffix=".json") as template_file:
        regex_template: str | Path = tag_names if isinstance(tag_names, str) else Path(template_file.name)
        if isinstance(tag_names, dict):
            with open(template_file.name, "w", encoding="utf-8") as template_file_write:
                json.dump(tag_names, template_file_write)
        process_pdf(
            args.command,
            args.name,
            args.key,
            openai_key,
            args.input,
            args.output,
            model,
            lang,
            mathml_version,
            overwrite,
            regex_template,
            prompt_creator,
            tag_count,
            zoom,
            args.password,
        )


def main():
    parser = argparse.ArgumentParser(description="PDF Accessibility with OpenAI")
    subparsers = parser.add_subparsers(title="Commands", dest="command", required=True)

    # Generate table summary subparser
    supported_files = "Supported file combinations: PDF -> PDF, Image -> TXT."
    supported_files += f" Supported images: {SUPPORTED_IMAGE_EXT}."
    parser_generate_table_summary = subparsers.add_parser(
        "generate-table-summary", help=f"Generate table summary. {supported_files}"
    )
    set_arguments(
        parser_generate_table_summary,
        [
            "name",
            "key",
            "input",
            "output",
            "password",
            "params",
        ],
    )
    parser_generate_table_summary.set_defaults(func=run_subcommand)

    # Generate alternate text images subparser
    supported_files = "Supported file combinations: PDF -> PDF, Image or MathML XML -> TXT."
    supported_files += f" Supported images: {SUPPORTED_IMAGE_EXT}."
    parser_generate_alt_text = subparsers.add_parser(
        "generate-alt-text", help=f"Generate alternate text for images. {supported_files}"
    )
    set_arguments(
        parser_generate_alt_text,
        [
            "name",
            "key",
            "input",
            "output",
            "password",
            "params",
        ],
        True,
        "PDF or image or XML",
    )
    parser_generate_alt_text.set_defaults(func=run_subcommand)

    # Generate MathML formula subparser
    supported_files = f"Supported file combinations: PDF -> PDF, Image -> XML. Supported images: {SUPPORTED_IMAGE_EXT}."
    parser_generate_mathml = subparsers.add_parser(
        "generate-mathml", help=f"Generate MathML for formulas. {supported_files}"
    )
    set_arguments(
        parser_generate_mathml,
        [
            "name",
            "key",
            "input",
            "output",
            "password",
            "params",
        ],
    )
    parser_generate_mathml.set_defaults(func=run_subcommand)

    # Config subparser
    parser_generate_config = subparsers.add_parser("config", help="Save the default configuration file.")
    set_arguments(parser_generate_config, ["output"], False, "JSON")
    parser_generate_config.set_defaults(func=run_config_subcommand)

    # Parse arguments
    try:
        args = parser.parse_args()
    except ExpectedException as e:
        logger.error(e.message)
        sys.exit(e.error_code)
    except SystemExit as e:
        if e.code != 0:
            logger.error(MESSAGE_ARG_GENERAL)
            sys.exit(EC_ARG_GENERAL)
        # This happens when --help is used, exit gracefully
        sys.exit(0)
    except Exception as e:
        logger.error("Failed to run the program:")
        logger.exception(e)
        sys.exit(1)

    if hasattr(args, "func"):
        # Check for updates only when help is not checked
        update_checker = DockerImageContainerUpdateChecker()
        # Check it in separate thread not to be delayed when there is slow or no internet connection
        update_thread = threading.Thread(target=update_checker.check_for_image_updates)
        update_thread.start()

        # Measure the time it takes to process the input
        start_time: float = time.time()
        current_time: str = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        logger.info(f"Processing started at: {current_time}")

        # Run subcommand
        try:
            args.func(args)
        except ExpectedException as e:
            logger.error(e.message)
            if e.sdk_error:
                logger.error(e.sdk_error)
            sys.exit(e.error_code)
        except Exception as e:
            # not expected exception -> print stack trace and what exception happened
            logger.error("Failed to run the program:")
            logger.exception(e)
            sys.exit(1)
        finally:
            elapsed_time: float = time.time() - start_time
            current_time = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
            logger.info(f"Processing finished at: {current_time}. Elapsed time: {elapsed_time:.2f} seconds")

            # Make sure to let update thread finish before exiting
            update_thread.join()
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
