import logging
from datetime import datetime
from os import path, makedirs
from typing import Callable, Sequence

from constants import SEMESTER_LIST, USER_INFO, ROOT_FOLDER_FOLDERS, get_path_level, COURSE_LIST, FILE_REFS_FLAT
from models.courses import Course
from models.files import File
from models.runtime_types import BulkResult, Progress, ModelAddChangeResult
from models.semesters import Semester
from web_session_manager import WebSessionManager

logger = logging.getLogger(__name__)


class ApiNavigator:
    def __init__(self, wsm: WebSessionManager):
        self.wsm = wsm

    def fetch_semester_data(self) -> dict[str, dict]:
        semester_list = self.wsm.get(SEMESTER_LIST).json().get("data")

        semesters = {semester.get("id"): {
            "name": semester.get("attributes").get("title"),
            "start": datetime.fromisoformat(semester.get("attributes").get("start")),
            "end": datetime.fromisoformat(semester.get("attributes").get("end")),
            "stud_id": semester.get("id"),
            "current": semester.get("attributes").get("is-current"),
            "user_id": self.wsm.user.id
        } for semester in semester_list}

        return semesters
        

    def get_user_info_via_session_token(self):
        res = self.wsm.get(USER_INFO)
        if res.status_code == 401:
            raise Exception("The studip login failed! Please check your login credentials and try again")
        json_data = res.json()
        return json_data.get("data").get("id") # stud_id


    def _relate_course_object_and_semester(self, course_obj: dict, semester_id):
        course_obj["semester_id"] = semester_id

    def get_course_list_for_user(self,
                                    get_db_semesters: Callable[[], BulkResult[Semester]],
                                    upsert_semester: Callable[[dict], ModelAddChangeResult[Semester]],
                                    upsert_courses: Callable[[list[dict]], BulkResult[Course]],
                                 ):
        if self.wsm.user.stud_id is None:
            raise Exception("stud ID missing")
        res = self.wsm.get(COURSE_LIST(self.wsm.user.stud_id))
        course_api_data = res.json().get("data")

        # prepare variable only fetch the actual data if at least one course requires it
        semesters_endpoint_data = {}
        # extract all semester stud_ids from the database
        semesters_in_db = get_db_semesters().items
        db_semester_stud_ids_ids = {semester.stud_id: semester.id for semester in semesters_in_db}
        courses = []
        for course in course_api_data:

            c = {
                "stud_id": course.get("id"),
                "name": course.get("attributes").get("title"),
                "user_id": self.wsm.user.id
            }


            start_semester_stud_id = course.get("relationships").get("start-semester").get("data").get("id")
            # check for each course if its start-semester is already in the database
            if start_semester_stud_id in db_semester_stud_ids_ids.keys():
                # print("Semester is already known", start_semester_stud_id, ": ", db_semester_stud_ids[start_semester_stud_id])
                self._relate_course_object_and_semester(c, db_semester_stud_ids_ids[start_semester_stud_id])
            else:
                if not semesters_endpoint_data:
                    print("Fetching Semester list...")
                    semesters_endpoint_data = self.fetch_semester_data()

                if not start_semester_stud_id in semesters_endpoint_data.keys():
                    print("start semester does not exist")
                    return

                # print("Inserting new Semester into database with stud_id: ", start_semester_stud_id)
                upsert_semester(semesters_endpoint_data[start_semester_stud_id])


                # get updated semester list
                semesters_in_db = get_db_semesters().items
                db_semester_stud_ids_ids = {semester.stud_id: semester.id for semester in semesters_in_db}
                self._relate_course_object_and_semester(c, db_semester_stud_ids_ids[start_semester_stud_id])

            courses.append(c)


        # insert courses
        upsert_courses(courses)

        return True

    def _download_file(self, file: File,file_mark_downloaded: Callable[[File], ModelAddChangeResult[File]], pre_gen_dirs: bool) -> bool:
        # same as: file.last_download_dt and not (file.last_download_dt < file.chdate) and path.exists(file.file_path)
        if not (not file.last_download_dt or file.last_download_dt < file.chdate or not path.exists(file.file_path)):
            return False # file does not need to be downloaded

        try:
            if not path.exists(file.file_dir):
                makedirs(file.file_dir)

            if not pre_gen_dirs:

                response = self.wsm.get(file.download_url)


                with open(file.file_path, "wb") as f:
                    f.write(response.content)
                file_mark_downloaded(file)

            return True

        except Exception as e:
            logger.error(e)

            return False
        
    def _clone_folder(self, course: Course,
                      all_folders_flat,
                      files_pre_update: Callable[[list[dict]], BulkResult[File]],
                      file_mark_downloaded: Callable[[File], ModelAddChangeResult[File]],
                      pre_gen_dirs: bool,
                      on_file_progress: Callable[[Progress[File]], None] | None = None,
                      ):
        folders = [{
            "id": f.get("id"),
            "name": f.get("attributes").get("name"),
            "file-url": f.get("relationships").get("file-refs").get("links").get("related"),
            "folder-count": f.get("relationships").get("folders").get("meta").get("count"),
            "parent-id": f.get("relationships").get("parent", {"data": {"id": ""}}).get("data").get("id"),
            "file-count": f.get("relationships").get("file-refs").get("meta").get("count")
            
        } for f in all_folders_flat[1::]] # exclude the root directory so the subdir path does not get ugly

        ## generate folderid: subdirectory dictionary
        folder_list = {}

        for folder in folders:
            parent_subidr = folder_list.get(folder["parent-id"], "")
            folder_list.update({folder["id"] : path.join(parent_subidr, folder["name"])})

        folder_list.update({all_folders_flat[0]["id"]: ""}) # add root folder so that later files inside root can be matched

        # fetch all files in the course and map them to folders in folder_list
        course_files_flat = self.wsm.get(FILE_REFS_FLAT(course.stud_id, 1000000)).json().get("data")
        files = [
            {
                "stud_id": f.get("id"),
                "name": f.get("attributes").get("name"),
                "subdir": folder_list[f.get("relationships").get("parent").get("data").get("id")], # match subdir with prev generated folder_list
                "course_id": course.id,
                "chdate": datetime.fromisoformat(f.get("attributes").get("chdate")),
                "download_url": f.get("meta").get("download-url"),
            }
            for f in course_files_flat
        ]

        # do DB updates/inserts first, then iterate over updated values. That way files can mark themselves
        # as downloaded or e.g. update their name if the file exists twice

        if len(files) < 1:
            return


        res_files: Sequence[File] = files_pre_update(files).items


        # group files and subdirectories
        grouped = {}
        for f in res_files:
            if not f.subdir in grouped:
                grouped[f.subdir] = []
            grouped[f.subdir] += [f]

        for subdir, files in grouped.items():
            level = get_path_level(subdir)
            downloaded_any = True
            for file in files:
                downloaded = self._download_file(file, file_mark_downloaded, pre_gen_dirs)
                if downloaded:
                    if downloaded_any:
                        # print subdir once
                        if subdir:
                            if on_file_progress:
                                on_file_progress(Progress(not pre_gen_dirs, subdir, depth=level))
                            level += 1
                        downloaded_any = False
                    if not pre_gen_dirs:
                        if on_file_progress:
                            on_file_progress(Progress(not pre_gen_dirs, file, depth=level))



    def sync_files_by_course(self, course: Course,
                                files_pre_update: Callable[[list[dict]], BulkResult[File]],
                                file_mark_downloaded: Callable[[File], ModelAddChangeResult[File]],
                                pre_gen_dirs: bool = False,
                                on_file_progress: Callable[[Progress[File]], None] | None = None,
                             ):
        root_folder_res = self.wsm.get(ROOT_FOLDER_FOLDERS(course.stud_id, 1000000))
        root_json = root_folder_res.json()
        if root_json.get("data") is None:
            print(f"> {course.name} has no file system!")
            logger.info(f"{course.name} has no file system!")
            return
        elif root_json.get("data")[0].get("attributes").get("is-empty"):
            print(f"> skipping course {course.effective_name} since it's empty")
            return

        print("\n", course.effective_name)
        self._clone_folder(course, root_json.get("data"), on_file_progress=on_file_progress, files_pre_update=files_pre_update, file_mark_downloaded=file_mark_downloaded, pre_gen_dirs=pre_gen_dirs)
