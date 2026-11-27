import base64
import logging
from pathlib import Path
from typing import Optional

from openai.types.chat.chat_completion import Choice
from pdfixsdk import (
    GetPdfix,
    PdfDoc,
    Pdfix,
    PdfRect,
    PdfStructElemEnumProcType,
    PdfTemplateQuery,
    PdsObject,
    PdsStructElement,
    PdsStructTree,
    PsFileStream,
    kDataFormatJson,
    kEnumNone,
    kEnumResultContinue,
    kEnumResultContinueSkip,
    kPdsStructChildElement,
    kPsReadOnly,
    kSaveFull,
)
from tqdm import tqdm

from ai import openai_prompt_with_image
from constants import SDK_ERROR_INVALID_PASSWORD
from exceptions import (
    OPENAI_STOP_EXCEPTIONS,
    ExpectedException,
    OpenAIInvalidMathmlException,
    OpenAINoTextException,
    PdfixFailedToLoadTemplateException,
    PdfixFailedToOpenException,
    PdfixFailedToSaveException,
    PdfixInitializeException,
    PdfixNoTagsException,
    PdfPasswordException,
)
from logger import get_logger
from page_renderer import render_page
from pdf_tag_group import PdfTagGroup
from prompt import PromptCreator
from utils import clean_mathml
from utils_sdk import (
    authorize_sdk,
    check_if_table_summary_exists,
    index_of_associated_file,
    set_alternate_text,
    set_associated_file_math_ml,
    set_table_summary,
)

logger: logging.Logger = get_logger("app_logger")

# Part of the progress bar (10 % to 95 %) filled while tags are processed
PROCESSING_PROGRESS: float = 85.0


def process_pdf(
    subcommand: str,
    license_name: Optional[str],
    license_key: Optional[str],
    openai_key: str,
    input_path: str,
    output_path: str,
    model: str,
    lang: str,
    mathml_version: str,
    overwrite: bool,
    regex_template: str | Path,
    prompt_creator: PromptCreator,
    surround_tags_count: int,
    zoom: float,
    password: str = "",
) -> None:
    ProcessPdf(
        subcommand,
        license_name,
        license_key,
        openai_key,
        input_path,
        output_path,
        model,
        lang,
        mathml_version,
        overwrite,
        regex_template,
        prompt_creator,
        surround_tags_count,
        zoom,
        password,
    ).process()


class ProcessPdf:
    """Enumerate and process matching structure elements in a PDF document."""

    def __init__(
        self,
        subcommand: str,
        license_name: Optional[str],
        license_key: Optional[str],
        openai_key: str,
        input_path: str,
        output_path: str,
        model: str,
        lang: str,
        mathml_version: str,
        overwrite: bool,
        regex_template: str | Path,
        prompt_creator: PromptCreator,
        surround_tags_count: int,
        zoom: float,
        password: str = "",
    ) -> None:
        """
        Initialize the ProcessPdf class.

        Args:
            subcommand (str): The subcommand to process.
            license_name (Optional[str]): The license name.
            license_key (Optional[str]): The license key.
            openai_key (str): The OpenAI key.
            input_path (str): The input path.
            output_path (str): The output path.
            model (str): The model to use.
            lang (str): The language to use.
            mathml_version (str): The MathML version to use.
            overwrite (bool): Whether to overwrite existing output.
            regex_template (str | Path): Regex or path to template JSON for matching tags.
            prompt_creator (PromptCreator): The prompt creator.
            surround_tags_count (int): The number of tags to surround.
            zoom (float): Zoom level for rendering the tags.
            password (str): Password of the PDF document, empty when it has none.
        """
        self.subcommand: str = subcommand
        self.license_name: Optional[str] = license_name
        self.license_key: Optional[str] = license_key
        self.openai_key: str = openai_key
        self.input_path: str = input_path
        self.output_path: str = output_path
        self.model: str = model
        self.lang: str = lang
        self.mathml_version: str = mathml_version
        self.overwrite: bool = overwrite
        self.regex_template: str | Path = regex_template
        self.prompt_creator: PromptCreator = prompt_creator
        self.tags_from_left: int = int(surround_tags_count / 2)
        self.zoom: float = zoom
        self.password: str = password

        self.pdfix: Optional[Pdfix] = None
        self.doc: Optional[PdfDoc] = None
        self.struct_tree: Optional[PdsStructTree] = None
        self.template_query: Optional[PdfTemplateQuery] = None
        self.enumeration_exception: Optional[BaseException] = None
        self.failed_tags: int = 0
        self.matching_tags: int = 0
        self.progress_bar: Optional[tqdm] = None
        self.progress_step: float = 0.0

    def process(self) -> None:
        """
        Open, enumerate, update, and save the PDF document.
        """
        with tqdm(total=100) as progress_bar:
            progress_bar.set_description("Initializing")

            self.pdfix = GetPdfix()
            if self.pdfix is None:
                raise PdfixInitializeException()

            authorize_sdk(self.pdfix, self.license_name, self.license_key)

            self.doc = self.pdfix.OpenDoc(self.input_path, self.password)
            if self.doc is None:
                if self.pdfix.GetErrorType() == SDK_ERROR_INVALID_PASSWORD:
                    raise PdfPasswordException(self.pdfix, self.input_path)
                raise PdfixFailedToOpenException(self.pdfix, self.input_path)

            self.struct_tree = self.doc.GetStructTree()
            if self.struct_tree is None:
                raise PdfixNoTagsException()

            self.template_query = self._load_template_query(self.doc)

            progress_bar.update(10)
            progress_bar.set_description("Processing elements")

            # Keep local references so the ctypes callbacks are not GC'd during enumeration.
            count_proc = PdfStructElemEnumProcType(self.count_matching_tags)
            enum_proc = PdfStructElemEnumProcType(self.enumerate_struct_tree)
            try:
                # Count matching tags first (cheap, no rendering) so every tag moves the progress by the same step
                self.matching_tags = 0
                self.doc.EnumStructTree(None, kEnumNone, count_proc, None)
                self.progress_bar = progress_bar
                self.progress_step = PROCESSING_PROGRESS / self.matching_tags if self.matching_tags > 0 else 0.0
                self.doc.EnumStructTree(None, kEnumNone, enum_proc, None)
            finally:
                self.struct_tree = None
                self.template_query = None
                self.progress_bar = None

            if self.enumeration_exception is not None:
                raise self.enumeration_exception

            if self.failed_tags > 0:
                logger.warning(f"{self.failed_tags} tag(s) were not changed because of the errors above.")

            # Document needs to be saved even if there is no change.
            progress_bar.n = 95
            progress_bar.set_description("Saving document")
            progress_bar.refresh()

            if not self.doc.Save(self.output_path, kSaveFull):
                raise PdfixFailedToSaveException(self.pdfix, self.output_path)

            progress_bar.n = 100
            progress_bar.set_description("Done")
            progress_bar.refresh()

    def _load_template_query(self, doc: PdfDoc) -> PdfTemplateQuery:
        """
        Load a PdfTemplateQuery from a regex string or a template JSON file.

        Args:
            doc (PdfDoc): Open PDF document.

        Returns:
            Loaded template query used to test structure elements.
        """
        if self.pdfix is None:
            raise PdfixInitializeException()

        template_query: Optional[PdfTemplateQuery] = doc.CreateTemplateQuery()
        if template_query is None:
            raise PdfixFailedToLoadTemplateException(self.pdfix, "Failed to create Template query")

        if isinstance(self.regex_template, str):
            if not template_query.LoadFromRegex(self.regex_template):
                raise PdfixFailedToLoadTemplateException(self.pdfix, "Failed to load template from regex")
        else:
            string_path: str = str(self.regex_template)
            stream: Optional[PsFileStream] = self.pdfix.CreateFileStream(string_path, kPsReadOnly)
            if stream is None:
                raise PdfixFailedToLoadTemplateException(self.pdfix, "Failed to create file stream for template")
            if not template_query.LoadFromStream(stream, kDataFormatJson):
                raise PdfixFailedToLoadTemplateException(self.pdfix, "Failed to load template from stream")

        return template_query

    def enumerate_struct_tree(self, document_pointer: int, parent_pointer: int, index: int, client_data: int) -> int:
        """
        Process a matching structure element during document enumeration.

        Args:
            document_pointer (int): Document pointer passed by PDFix SDK (unused).
            parent_pointer (int): Parent struct element pointer, or 0 for the root.
            index (int): Child index under the parent.
            client_data (int): Client data pointer passed by PDFix SDK (unused).

        Returns:
            Enumeration result code; always continues to the next element.
        """
        if self.enumeration_exception is not None:
            return kEnumResultContinue

        parent, element = self.resolve_struct_element(parent_pointer, index)
        if parent is None or element is None:
            return kEnumResultContinue

        if self.template_query is None:
            logger.error("Template query is not initialized")
            return kEnumResultContinue

        if not self.template_query.TestStructElement(element):
            return kEnumResultContinue

        try:
            group = PdfTagGroup(parent, index, self.tags_from_left)
            self.process_struct_element(group)
        except BaseException as exception:
            # ctypes callbacks cannot safely propagate Python exceptions, raise it after the enumeration
            self.enumeration_exception = exception
        finally:
            if self.progress_bar is not None:
                self.progress_bar.update(self.progress_step)

        # Preserve the previous traversal behavior: matched tags are processed as one unit,
        # so nested structure elements below them are not visited as separate matches.
        return kEnumResultContinueSkip

    def count_matching_tags(self, document_pointer: int, parent_pointer: int, index: int, client_data: int) -> int:
        """
        Callback for struct tree enumeration that counts tags matching the tag filter.

        Args:
            document_pointer (int): Document pointer passed by PDFix SDK (unused).
            parent_pointer (int): Parent struct element pointer, or 0 for the root.
            index (int): Child index under the parent.
            client_data (int): Client data pointer passed by PDFix SDK (unused).

        Returns:
            Enumeration result code; tags inside a matching tag are skipped as in processing.
        """
        parent, element = self.resolve_struct_element(parent_pointer, index)
        if parent is None or element is None or self.template_query is None:
            return kEnumResultContinue
        if not self.template_query.TestStructElement(element):
            return kEnumResultContinue
        self.matching_tags += 1
        return kEnumResultContinueSkip

    def resolve_struct_element(
        self, parent_pointer: int, index: int
    ) -> tuple[Optional[PdsStructElement], Optional[PdsStructElement]]:
        """
        Resolve parent and child elements from enumeration callback arguments.

        Args:
            parent_pointer (int): Parent struct element pointer, or 0 for the root.
            index (int): Child index under the parent.

        Returns:
            Tuple containing parent and child struct elements, or None if the parent or child is not found.
        """
        if self.struct_tree is None:
            return None, None

        parent: PdsStructElement
        if parent_pointer:
            parent = PdsStructElement(parent_pointer)
        else:
            root_object: Optional[PdsObject] = self.struct_tree.GetObject()
            if root_object is None:
                return None, None
            root_element: Optional[PdsStructElement] = self.struct_tree.GetStructElementFromObject(root_object)
            if root_element is None:
                return None, None
            parent = root_element

        if parent.GetChildType(index) != kPdsStructChildElement:
            return parent, None

        child_object: Optional[PdsObject] = parent.GetChildObject(index)
        if child_object is None:
            return parent, None

        return parent, self.struct_tree.GetStructElementFromObject(child_object)

    def process_struct_element(self, group: PdfTagGroup) -> None:
        """
        Generate and apply OpenAI output for one matching structure element.

        Args:
            group (PdfTagGroup): Group of tags to process.
        """
        element: PdsStructElement = group.tags[group.target_index]
        element_obj: Optional[PdsObject] = element.GetObject()
        if self.pdfix is None or self.doc is None or element_obj is None:
            return

        # For logging purposes, for example "Figure [obj: 12, id: fig1]"; the id is often empty
        element_id: str = element.GetId()
        element_log_id: str = f"{element.GetType(False)} [obj: {element_obj.GetId()}"
        element_log_id += f", id: {element_id}]" if element_id else "]"
        # " on page N" once the page is known
        on_page: str = ""

        try:
            # Check overwrite flag
            af_index: int = -1
            if self.subcommand == "generate-alt-text":
                if not self.overwrite and element.GetAlt():
                    logger.info(f"Skipping [{element_log_id}]: alternate text already exists")
                    return
            elif self.subcommand == "generate-table-summary":
                if not self.overwrite and check_if_table_summary_exists(element):
                    logger.info(f"Skipping [{element_log_id}]: table summary already exists")
                    return
            elif self.subcommand == "generate-mathml":
                af_index = index_of_associated_file(element, self.mathml_version)
                if af_index > -1 and not self.overwrite:
                    logger.info(f"Skipping [{element_log_id}]: MathML associated file already exists")
                    return

            # The page number may be written only in child objects
            page_num: int = element.GetPageNumber(0)
            if page_num == -1:
                for index in range(0, element.GetNumChildren()):
                    page_num = element.GetChildPageNumber(index)
                    if page_num != -1:
                        break
            if page_num == -1:
                logger.warning(f"Skipping [{element_log_id}]: can't determine the page number")
                return

            on_page = f" on page {page_num + 1}"
            bbox: PdfRect = element.GetBBox(page_num)
            if bbox.left == bbox.right or bbox.top == bbox.bottom:
                logger.warning(f"Skipping [{element_log_id}]{on_page}: can't determine the bounding box")
                return

            data: bytearray = render_page(self.pdfix, self.doc, page_num, bbox, self.zoom)
            base64_image: str = f"data:image/jpeg;base64,{base64.b64encode(data).decode('utf-8')}"

            prompt: PromptCreator = self.prompt_creator.clone()
            prompt.add_surrounding(group)
            response: Choice = openai_prompt_with_image(
                base64_image,
                self.openai_key,
                self.model,
                self.lang,
                self.mathml_version,
                prompt,
            )

            content: Optional[str] = response.message.content
            if not content or not content.strip():
                raise OpenAINoTextException()
            content = content.strip()

            if self.subcommand == "generate-alt-text":
                set_alternate_text(element, content)
                logger.info(f"Alternate text set for [{element_log_id}]{on_page}")
            elif self.subcommand == "generate-table-summary":
                set_table_summary(element, content)
                logger.info(f"Table summary set for [{element_log_id}]{on_page}")
            elif self.subcommand == "generate-mathml":
                # The existing MathML is changed only when there is a valid new one
                mathml: Optional[str] = clean_mathml(content)
                if mathml is None:
                    raise OpenAIInvalidMathmlException("MathML is not changed.")
                while af_index > -1:
                    element.RemoveAssociatedFile(af_index)
                    af_index = index_of_associated_file(element, self.mathml_version)
                if set_associated_file_math_ml(element, mathml, self.mathml_version):
                    logger.info(f"MathML added to [{element_log_id}]{on_page}")

        except OPENAI_STOP_EXCEPTIONS:
            # Would fail in the same way for every other tag
            raise
        except ExpectedException as exception:
            # Write the error and continue with the next tag
            self.failed_tags += 1
            logger.warning(f"Skipping [{element_log_id}]{on_page}: {exception.message}")
            if exception.sdk_error:
                logger.warning(exception.sdk_error)
