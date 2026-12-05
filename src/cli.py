from argparse import ArgumentParser, Namespace
from collections import defaultdict
from getpass import getpass
from logging import getLogger
from os import path, pardir, makedirs, getcwd
from typing import Sequence
from urllib.parse import urlparse

from filelock import FileLock, Timeout
from sqlalchemy import Engine, asc
from tabulate import tabulate

from constants import print_indent, stupid_sync_lock_path
from core import StupidCore
from models.files import File
from models.runtime_types import ResState, Progress
from models.courses import Course
from models.users import User
from web_session_manager import WebSessionManager

logger = getLogger(__name__)

def print_course_select(all_courses):
        
        # group the courses by semester start
        grouped = defaultdict(list)
        for course in all_courses:
            grouped[course.semester.start].append(course)

        rows = []
        for _semester_start, courses in sorted(grouped.items(), key = lambda g: g[0]): # sort by semester start
            for course in courses:
                rows.append([course.id, course.effective_name])
            rows.append(["", ""])

        print(tabulate(
            rows,
            headers=["ID", "Name",],
            tablefmt="rst"
        ))


class CLI:
    def __init__(self, engine: Engine, cmd: Namespace) -> None:
        # database engine as attribute
        self.engine: Engine = engine
        self.cmd: Namespace = cmd
        self.core = StupidCore(self.engine, self.cmd.username)
    @staticmethod
    def parse_args() -> Namespace:
        """this static method parses the given command line arguments and returns a corresponding Namespace object"""
        # main arg parser
        parser = ArgumentParser()
        # flag for a gui mode in the future
        parser.add_argument("--gui", action="store_true")
        parser.add_argument("--username", "-u", help="Username")
        subparsers = parser.add_subparsers(dest="cmd")

        # user parser
        parser_user = subparsers.add_parser("users", help="Get user info")
        parser_user.add_argument("user_cmd", choices=["list", "add", "remove", "change_password", "check_login", "set_favorite"])

        # file parser
        parser_files = subparsers.add_parser("files", help="Get file info")
        parser_files.add_argument("file_cmd", choices=[None, "sync"], help="choose what to do with files")
        parser_files.add_argument("--all-courses", "-a", action="store_true", help="sync the files of all courses that are in the selected semesters (defaults to the current semester refer to -s for more)")
        parser_files.add_argument("--courses", "-c", help="choose which courses to sync, you need to provide the course id's with commas seperated")
        parser_files.add_argument("--all-semesters", "-s", action="store_true", help="if possible select not only your current semester but all semesters")
        parser_files.add_argument("--here", action="store_true", help="try to update files in the current directory")
        parser_files.add_argument("--pre-gen-dirs", action="store_true", help="do not update any files just generate directories")

        # course parser
        parser_course = subparsers.add_parser("courses", help="Manage your courses")
        parser_course.add_argument("course_cmd", choices=["sync", "list"])

        # semester parser
        parser_semesters = subparsers.add_parser("semesters", help="Manage semesters")
        parser_semesters.add_argument("semester_cmd", choices=["sync", "list"])



        return parser.parse_args()




    def users_list(self):
        users = self.core.get_users().items

        for u in users:
            print(u.username)

    def users_add(self):
        url = input("Enter url to stud.ip instance (e.g. 'https://studip.example.com'): ")
        url_parsed = urlparse(url)

        # check if valid url was entered
        if not (url_parsed.scheme and url_parsed.netloc):
            raise ValueError("Invalid url")

        if self.cmd.username:
            username = self.cmd.username
        else:
            print("Please enter details for adding user")
            username = input("Username: ")

        password = getpass(f"Enter {username}'s password: ", )  # echo_char="*" for later python =< 3.14

        sync_dir = input(
            f"Enter directory to sync to if empty defaults to {path.join(path.expanduser("~"), "stupid")}: ")

        if sync_dir.strip() == "":
            sync_dir = path.join(path.expanduser("~"), "stupid")

        if not path.exists(path.abspath(path.join(sync_dir, pardir))):
            raise ValueError("Directory does not exist")

        makedirs(sync_dir, exist_ok=True)

        res = self.core.add_user(username, password, url, sync_dir)
        if res.success:
            print("User added successfully")
        else:
            print(f"User could not be added, got the following errors:\n{res.errors}")


    def users_change_password(self):
        if self.cmd.username:
            username = self.cmd.username
        else:
            username = input("Username: ")
        password = getpass("New Password: ", )  # echo_char="*" for later python =< 3.14

        res = self.core.change_user_password(username, password)
        if res.success == ResState.WIN:
            print("Password changed successfully")
        else:
            print(f"Password could not be changed, got the following errors:\n{res.errors}")


    def users_remove(self):
        pass

    # TODO: is this used?
    def users_check_login(self):
        user = self.core.__get_user()

        with WebSessionManager(user, self.__get_keyring_pass(str(user.id))) as session:
            session.__show_cookies()
            # nav = Navigator(self.engine, session, user)

    def users_set_favorite(self):
        all_users: Sequence[User] = self.core.get_users().items
        print(tabulate(
            [[u.id, u.username, u.base_url, u.is_favorite] for u in all_users],
            headers=["ID", "Username", "URL", "Favorite"],
            tablefmt="rst"
        ))
        user_id = int(input("ID of the user you want to favorite: "))

        usr = next((x for x in all_users if x.id == user_id), None)
        if usr:
            self.core.set_default_user(usr.username)
        else:
            logger.error("User not found!")

    def files_sync(self):
        def course_progress(p: Progress[Course]) -> None:
            print(f"now syncing: {p.item.name}")

        def file_progress(p: Progress[File]) -> None:
            if type(p.item) == str:
                print_indent(f"{p.item}{' \u2713' if p.executed  else ''}", p.depth)
            else:
                print_indent(f"{p.item.name} \u2713", p.depth)

        if self.cmd.here:
            courses = self.core.get_courses_by_directory(getcwd()).items

        elif self.cmd.all_courses:
            courses = None

        else:
            if self.cmd.courses:
                selected_c_ids = self.cmd.courses.split(",")
            else:
                print("Since you have entered any courses you have to select them manually: ")

                all_courses = self.core.get_courses(order_by=asc(Course.name), load_sem=True).items

                print_course_select(all_courses)

                selected_c_ids = input("Select comma separated course IDs to sync e.g. '1,4,7': ").split(",")

            courses = self.core.get_courses(Course.id.in_(selected_c_ids)).items

        self.core.sync_files(courses=courses, on_course_progress=course_progress, on_file_progress=file_progress)

    def courses_list(self):
        print_course_select(self.core.get_courses().items)

    def courses_sync(self):
        self.core.sync_courses()



    def semesters_list(self):
        semes = self.core.get_semesters().items
        print(tabulate(
            [[s.id, s.name] for s in semes],
            headers=["ID", "Name",],
            tablefmt="rst"
        ))

    def semesters_sync(self):
        pass
        

    def run_cli(self):
        cmd = self.cmd

        lock = FileLock(stupid_sync_lock_path())

        try:
            lock.acquire(blocking=False)
        except Timeout:
            print("Another stupid instance seems to be doing something important, please stand by...")

        with lock:
            if cmd.cmd == "users":
                if cmd.user_cmd == "list":
                    self.users_list()

                elif cmd.user_cmd == "add":
                    self.users_add()
                elif cmd.user_cmd == "change_password":
                    self.users_change_password()

                elif cmd.user_cmd == "remove":
                    self.users_remove()

                elif cmd.user_cmd == "check_login":
                    self.users_check_login()

                elif cmd.user_cmd == "set_favorite":
                    self.users_set_favorite()


            elif cmd.cmd == "files":
                if cmd.file_cmd == "sync":
                    self.files_sync()

            elif cmd.cmd == "courses":
                if cmd.course_cmd == "list":
                    self.courses_list()

                if cmd.course_cmd == "sync":
                    self.courses_sync()

            elif cmd.cmd == "semesters":
                if cmd.semester_cmd == "list":
                    self.semesters_list()

                elif cmd.semester_cmd == "sync":
                    self.semesters_sync()


