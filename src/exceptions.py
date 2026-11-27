from pdfixsdk import Pdfix

EC_ARG_GENERAL: int = 10
EC_ARG_INVALID_REGEX_OR_TEMPLATE: int = 11
EC_ARG_PARAMS: int = 12
EC_ARG_OUTPUT_FOLDER_NOT_EXISTS: int = 13
EC_ARG_INPUT_NOT_PDF: int = 14
EC_ARG_INPUT_NOT_IMAGE: int = 15
EC_ARG_INPUT_NOT_XML: int = 16
EC_ARG_OUTPUT_EXTENSION: int = 17
EC_ARG_ZOOM: int = 18
EC_ARG_OPENAI_KEY: int = 19

EC_PDFIX_INITIALIZE: int = 20
EC_PDFIX_ACTIVATION_FAILED: int = 21
EC_PDFIX_AUTHORIZATION_FAILED: int = 22
EC_PDFIX_FAILED_TO_RENDER: int = 23
EC_PDFIX_FAILED_TO_OPEN: int = 24
EC_PDFIX_FAILED_TO_SAVE: int = 25
EC_PDFIX_NO_TAGS: int = 26
EC_PDFIX_FAILED_TO_LOAD_TEMPLATE: int = 27

EC_OPENAI_GENERAL_ERROR: int = 30
EC_OPENAI_AUTHENTICATION_FAILED: int = 31
EC_OPENAI_RATE_LIMIT_ERROR: int = 32
EC_OPENAI_SERVICE_UNAVAILABLE: int = 33
EC_OPENAI_MODEL_NOT_AVAILABLE: int = 34
EC_OPENAI_INVALID_MATHML: int = 35
EC_OPENAI_NO_TEXT: int = 36
EC_PDF_PASSWORD: int = 37

MESSAGE_ARG_GENERAL: str = "Failed to parse arguments. Please check the usage and try again."
MESSAGE_ARG_INVALID_REGEX_OR_TEMPLATE: str = "Invalid regex or template. Please check the usage and try again."
MESSAGE_ARG_PARAMS: str = "Missing or invalid parameters."
MESSAGE_ARG_OUTPUT_FOLDER_NOT_EXISTS: str = "Output folder does not exist."
MESSAGE_ARG_INPUT_NOT_PDF: str = "Input file must be an existing PDF document."
MESSAGE_ARG_INPUT_NOT_IMAGE: str = "Input file must be an existing image file (JPG, JPEG, PNG or BMP)."
MESSAGE_ARG_INPUT_NOT_XML: str = "Input file must be an existing MathML XML file."
# Message of the output extension error depends on the command
MESSAGE_ARG_OUTPUT_NOT_PDF_OR_TXT: str = "Output file must be PDF document or TXT file."
MESSAGE_ARG_OUTPUT_NOT_PDF_OR_XML: str = "Output file must be PDF document or XML file."
MESSAGE_ARG_ZOOM: str = "Zoom level must be between 1.0 and 4.0."
MESSAGE_ARG_OPENAI_KEY: str = "OpenAI API key is missing."

MESSAGE_PDFIX_INITIALIZE: str = "Failed to initialize PDFix SDK."
MESSAGE_PDFIX_ACTIVATION_FAILED: str = "Failed to activate PDFix SDK account."
MESSAGE_PDFIX_AUTHORIZATION_FAILED: str = "Failed to authorize PDFix SDK account."
MESSAGE_PDFIX_FAILED_TO_RENDER: str = "Failed to render PDF Page into image."
MESSAGE_PDFIX_FAILED_TO_OPEN: str = "Failed to open PDF document."
MESSAGE_PDFIX_FAILED_TO_SAVE: str = "Failed to save PDF document."
MESSAGE_PDFIX_NO_TAGS: str = "PDF document has no tags."
MESSAGE_PDFIX_FAILED_TO_LOAD_TEMPLATE: str = "Failed to load template file."

MESSAGE_OPENAI_GENERAL_ERROR: str = "OpenAI service error occurred while processing the request."
MESSAGE_OPENAI_AUTHENTICATION_FAILED: str = "OpenAI Api Key failed to authenticate."
MESSAGE_OPENAI_RATE_LIMIT_ERROR: str = (
    "You exceeded your current quota, please check your OpenAI plan and billing details."
)
MESSAGE_OPENAI_SERVICE_UNAVAILABLE: str = "OpenAI service is temporarily unavailable. Please try again later."
MESSAGE_OPENAI_MODEL_NOT_AVAILABLE: str = "OpenAI model is not available for this OpenAI API key."
MESSAGE_OPENAI_INVALID_MATHML: str = "OpenAI did not return valid MathML."
MESSAGE_OPENAI_NO_TEXT: str = "OpenAI returned no text."
MESSAGE_PDF_PASSWORD: str = "PDF document is password-protected. Remove the password with another action first."


def format_sdk_error(pdfix: Pdfix) -> str:
    """
    Latest PDFix SDK error as one readable line.

    Args:
        pdfix (Pdfix): Pdfix sdk instance.

    Returns:
        For example "PDFix SDK error 5: File or directory not found.".
    """
    pdfix_error_code: int = pdfix.GetErrorType()
    # PDFix SDK returns error text as bytes
    pdfix_error: bytes | str = pdfix.GetError()
    pdfix_error_text: str = (
        pdfix_error.decode("utf-8", errors="replace") if isinstance(pdfix_error, bytes) else str(pdfix_error)
    )
    return f"PDFix SDK error {pdfix_error_code}: {pdfix_error_text}"


class ExpectedException(BaseException):
    def __init__(self, error_code: int) -> None:
        self.error_code: int = error_code
        self.message: str = ""
        # Error text from PDFix SDK, logged on its own line after the message
        self.sdk_error: str = ""

    def _add_note(self, note: str) -> None:
        self.message = note

    def __str__(self) -> str:
        return self.message


class ArgumentException(ExpectedException):
    def __init__(self, message: str = MESSAGE_ARG_GENERAL, error_code: int = EC_ARG_GENERAL) -> None:
        super().__init__(error_code)
        self._add_note(message)


class InvalidRegexOrTemplateException(ArgumentException):
    def __init__(self) -> None:
        super().__init__(MESSAGE_ARG_INVALID_REGEX_OR_TEMPLATE, EC_ARG_INVALID_REGEX_OR_TEMPLATE)


class ArgumentParamsException(ArgumentException):
    def __init__(self, detail: str) -> None:
        super().__init__(f"{MESSAGE_ARG_PARAMS} {detail}", EC_ARG_PARAMS)


class ArgumentOutputFolderNotExistsException(ArgumentException):
    def __init__(self, path: str) -> None:
        super().__init__(f"{MESSAGE_ARG_OUTPUT_FOLDER_NOT_EXISTS} {path}", EC_ARG_OUTPUT_FOLDER_NOT_EXISTS)


class ArgumentInputNotPdfException(ArgumentException):
    def __init__(self, path: str) -> None:
        super().__init__(f"{MESSAGE_ARG_INPUT_NOT_PDF} {path}", EC_ARG_INPUT_NOT_PDF)


class ArgumentInputNotImageException(ArgumentException):
    def __init__(self, path: str) -> None:
        super().__init__(f"{MESSAGE_ARG_INPUT_NOT_IMAGE} {path}", EC_ARG_INPUT_NOT_IMAGE)


class ArgumentInputNotXmlException(ArgumentException):
    def __init__(self, path: str) -> None:
        super().__init__(f"{MESSAGE_ARG_INPUT_NOT_XML} {path}", EC_ARG_INPUT_NOT_XML)


class ArgumentOutputExtensionException(ArgumentException):
    def __init__(self, message: str) -> None:
        super().__init__(message, EC_ARG_OUTPUT_EXTENSION)


class ArgumentZoomException(ArgumentException):
    def __init__(self) -> None:
        super().__init__(MESSAGE_ARG_ZOOM, EC_ARG_ZOOM)


class ArgumentOpenAIKeyException(ArgumentException):
    def __init__(self) -> None:
        super().__init__(MESSAGE_ARG_OPENAI_KEY, EC_ARG_OPENAI_KEY)


class PdfixInitializeException(ExpectedException):
    def __init__(self) -> None:
        super().__init__(EC_PDFIX_INITIALIZE)
        self._add_note(MESSAGE_PDFIX_INITIALIZE)


class PdfixException(ExpectedException):
    def __init__(self, pdfix: Pdfix, error_code: int, message: str = "") -> None:
        super().__init__(error_code)
        self._add_note(message.strip())
        self.sdk_error = format_sdk_error(pdfix)


class PdfixActivationException(PdfixException):
    def __init__(self, pdfix: Pdfix) -> None:
        super().__init__(pdfix, EC_PDFIX_ACTIVATION_FAILED, MESSAGE_PDFIX_ACTIVATION_FAILED)


class PdfixAuthorizationException(PdfixException):
    def __init__(self, pdfix: Pdfix) -> None:
        super().__init__(pdfix, EC_PDFIX_AUTHORIZATION_FAILED, MESSAGE_PDFIX_AUTHORIZATION_FAILED)


class PdfixFailedToRenderException(PdfixException):
    def __init__(self, pdfix: Pdfix, message: str = "") -> None:
        super().__init__(pdfix, EC_PDFIX_FAILED_TO_RENDER, f"{MESSAGE_PDFIX_FAILED_TO_RENDER} {message}")


class PdfixFailedToOpenException(PdfixException):
    def __init__(self, pdfix: Pdfix, pdf_path: str = "") -> None:
        super().__init__(pdfix, EC_PDFIX_FAILED_TO_OPEN, f"{MESSAGE_PDFIX_FAILED_TO_OPEN} {pdf_path}")


class PdfixFailedToSaveException(PdfixException):
    def __init__(self, pdfix: Pdfix, message: str = "") -> None:
        super().__init__(pdfix, EC_PDFIX_FAILED_TO_SAVE, f"{MESSAGE_PDFIX_FAILED_TO_SAVE} {message}")


class PdfixNoTagsException(ExpectedException):
    def __init__(self) -> None:
        # PDFix SDK reports no error when the document has no structure tree
        super().__init__(EC_PDFIX_NO_TAGS)
        self._add_note(MESSAGE_PDFIX_NO_TAGS)


class PdfixFailedToLoadTemplateException(PdfixException):
    def __init__(self, pdfix: Pdfix, message: str = "") -> None:
        super().__init__(pdfix, EC_PDFIX_FAILED_TO_LOAD_TEMPLATE, f"{MESSAGE_PDFIX_FAILED_TO_LOAD_TEMPLATE} {message}")


class OpenAIException(ExpectedException):
    def __init__(self, error_code: int, message: str) -> None:
        super().__init__(error_code)
        self._add_note(message.strip())


class OpenAIGeneralException(OpenAIException):
    def __init__(self, message: str = "") -> None:
        super().__init__(EC_OPENAI_GENERAL_ERROR, f"{MESSAGE_OPENAI_GENERAL_ERROR} {message}")


class OpenAIAuthenticationException(OpenAIException):
    def __init__(self, message: str = "") -> None:
        super().__init__(EC_OPENAI_AUTHENTICATION_FAILED, f"{MESSAGE_OPENAI_AUTHENTICATION_FAILED} {message}")


class OpenAIRateLimitException(OpenAIException):
    def __init__(self, message: str = "") -> None:
        super().__init__(EC_OPENAI_RATE_LIMIT_ERROR, f"{MESSAGE_OPENAI_RATE_LIMIT_ERROR} {message}")


class OpenAIServiceUnavailableException(OpenAIException):
    def __init__(self, message: str = "") -> None:
        super().__init__(EC_OPENAI_SERVICE_UNAVAILABLE, f"{MESSAGE_OPENAI_SERVICE_UNAVAILABLE} {message}")


class OpenAIModelNotAvailableException(OpenAIException):
    def __init__(self, message: str = "") -> None:
        super().__init__(EC_OPENAI_MODEL_NOT_AVAILABLE, f"{MESSAGE_OPENAI_MODEL_NOT_AVAILABLE} {message}")


class OpenAIInvalidMathmlException(OpenAIException):
    def __init__(self, message: str = "") -> None:
        super().__init__(EC_OPENAI_INVALID_MATHML, f"{MESSAGE_OPENAI_INVALID_MATHML} {message}")


class OpenAINoTextException(OpenAIException):
    def __init__(self, message: str = "") -> None:
        super().__init__(EC_OPENAI_NO_TEXT, f"{MESSAGE_OPENAI_NO_TEXT} {message}")


# Errors that fail for every tag in the same way (key, quota, service, model): PDF -> PDF stops on them
OPENAI_STOP_EXCEPTIONS: tuple[type[OpenAIException], ...] = (
    OpenAIAuthenticationException,
    OpenAIRateLimitException,
    OpenAIServiceUnavailableException,
    OpenAIModelNotAvailableException,
)


class PdfPasswordException(PdfixException):
    def __init__(self, pdfix: Pdfix, pdf_path: str = "") -> None:
        super().__init__(pdfix, EC_PDF_PASSWORD, f"{MESSAGE_PDF_PASSWORD} {pdf_path}")
