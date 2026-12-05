import unicodedata
from logging import getLogger
from os import path, makedirs, pardir, environ as env

from pathvalidate import sanitize_filename, sanitize_filepath
from platformdirs import user_data_dir, user_runtime_dir
from urllib.parse import urljoin

logger = getLogger(__name__)

# endpoints
EP_LOGIN = "/dispatch.php/login"
EP_START = "/dispatch.php/start/index"
EP_COURSES = "/dispatch.php/my_courses"
EP_MESSAGES_OVERVIEW = "/dispatch.php/messages/overview"
EP_FILE_DIR_PAGE = "/dispatch.php/course/files?cid="
EP_FILE_FLAT_PAGE = "/dispatch.php/course/files/flat?cid="
EP_DOWNLOAD_NEWEST_FILES = "/dispatch.php/course/files/newest_files?cid="

API_VERSION = "/jsonapi.php/v1/"
USER_INFO = urljoin(API_VERSION, "users/me")
ROOT_FOLDER_FOLDERS = lambda course_id, page_limit: urljoin(API_VERSION, f"courses/{course_id}/folders?page[limit]={page_limit}")
FILE_REFS_FLAT = lambda course_id, page_limit: urljoin(API_VERSION, f"courses/{course_id}/file-refs?page[limit]={page_limit}")
COURSE_LIST = lambda user_id: urljoin(API_VERSION, f"users/{user_id}/courses")
SEMESTER_LIST = urljoin(API_VERSION, "semesters")


def safe_filename(name: str) -> str:
    name = unicodedata.normalize("NFC", name)
    name = sanitize_filename(name, replacement_text="_")
    return name

def safe_filepath(name: str) -> str:
    name = unicodedata.normalize("NFC", name)
    name = sanitize_filepath(name, replacement_text="_")
    return name

def print_indent(string, indent: int):
    # unicode = "\u02ea" # 
    # unicode = "\u21aa" # ↪
    unicode = "\u2937" # ⤷
    print_symbol = unicode if indent > 0 else ""
    print(' ' * indent, print_symbol, string)

def get_path_level(p) -> int:
    return len(path.split(p))

def get_app_dir() -> str:
    debug_mode = env.get("DEBUG", default="True") == "True"

    pd_dir: str = user_data_dir(appname="stupid", appauthor="lennik") if not debug_mode else path.abspath(
        path.join(path.dirname(path.realpath(__file__)), pardir, ".data"))

    makedirs(pd_dir, exist_ok=True)

    logger.info("Found the following data path: " + pd_dir, )

    return pd_dir

def get_runtime_dir() -> str:
    debug_mode = env.get("DEBUG", default="True") == "True"

    runtime_dir: str = user_runtime_dir(appname="stupid", appauthor="lennik") if not debug_mode else path.abspath(
        path.join(path.dirname(path.realpath(__file__)), pardir, ".data", "runtime")
    )

    logger.info("Found the following runtime path: " + runtime_dir, )

    return runtime_dir

def stupid_sync_lock_path() -> str:
    return path.join(get_runtime_dir(), "stupid.lock")

def get_db_url() -> str:
    """
    this static method returns the correct file path for the database.
    for development use DEBUG=True and the db is saved to /PROJECT_ROOT/.data
    """
    return f"sqlite:///{path.join(get_app_dir(), 'db.sqlite')}"
