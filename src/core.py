from logging import getLogger
from os import path
from typing import Sequence, Callable

import keyring
from pathvalidate import sanitize_filename
from sqlalchemy import Engine, update, true, select
from sqlalchemy import case, ColumnElement
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session as DB_Session, selectinload

from api_navigator import ApiNavigator
from errors import NoUserFoundError, NoCoursesInDirectoryError, NoSemestersFoundError
from models.courses import Course
from models.files import File
from models.runtime_types import ResState, BulkResult, ModelAddChangeResult, Progress
from models.secrets_fallback import SecretsFallback
from models.semesters import Semester
from models.users import User
from web_session_manager import WebSessionManager

logger = getLogger(__name__)


class StupidCore:
    def __init__(self, engine: Engine, executing_username: str | None) -> None:
        self.engine = engine
        self.executing_username = executing_username

    def __get_current_semester(self) -> Semester:
        with (DB_Session(self.engine) as session):
            res = session.scalar(select(Semester).where(Semester.current.is_(True)))
        if res:
            return res
        raise NoSemestersFoundError()

    def __get_user(self, username: str = "") -> User:
        if not username:
            username = self.executing_username
        with DB_Session(self.engine) as session:
            if username:
                user = session.scalar(select(User).where(User.username == username))
            else:
                logger.info("no user specified - trying to get favorite user")
                user = session.scalar(select(User).where(User.is_favorite.is_(True)))
                if user:
                    logger.info("got user: " + str(user.username))
                    return user

                logger.info("no favorite user set - trying to get first user")
                user = session.query(User).first()

        if not user:
            raise NoUserFoundError()

        logger.info("got user: " + str(user.username))

        return user


    def __get_keyring_pass(self, key: str) -> str | None:
        pw = None
        try:
            pw = keyring.get_password("stupid", key)
        except:
            logger.warning("keyring not supported or unavailable, using unsecure alternative")
            with DB_Session(self.engine) as session:
                res = session.scalar(select(SecretsFallback).where(SecretsFallback.id == key))
                if res:
                    pw = res.value

        if not pw:
            logger.error("No password found, please set one with 'stupid users change_password'")

        return pw


    def __set_keyring_pass(self, key: str, val: str) -> None:
        try:
            keyring.set_password("stupid", key, val)
        except:
            logger.warning("keyring not supported or unavailable, using unsecure alternative")
            with DB_Session(self.engine) as session:
                fb = SecretsFallback(id=key, value=val)
                session.add(fb)
                session.commit()


    # region User

    def add_user(self, name: str, password: str, base_url: str, sync_dir: str) -> ModelAddChangeResult[User]:
        user = User(username=name.strip(), base_url=base_url, sync_dir=sync_dir)

        with DB_Session(self.engine) as session:
            try:
                session.add(user)
                session.flush()  # using flush here, we need user.id but do not want to commit, because get stud_id can fail

                # login and get stud_id for user
                with WebSessionManager(user, password) as wsm:
                    nav = ApiNavigator(wsm)
                    user.stud_id = nav.get_user_info_via_session_token()
                logger.info(user.stud_id)

                session.commit()
                session.refresh(user)

                # now setting password so it is not orphaned on fail of stud_id
                self.__set_keyring_pass(str(user.id), password)
                check_pass = self.__get_keyring_pass(str(user.id))
                if check_pass == password:
                    logger.info("Password set successfully")

                logger.info(f"Successfully added user {name}")

                return ModelAddChangeResult(success=ResState.WIN, item=user)

            except Exception as e:
                session.rollback()
                logger.error(e)
                return ModelAddChangeResult(success=ResState.WIN, errors=[e])

    def change_user_password(self, username: str, password: str) -> ModelAddChangeResult[User]:
        with DB_Session(self.engine) as session:
            user = session.scalar(select(User).where(User.username == username))
            if user:
                user_id = user.id
            else:
                logger.error("User not found!")

        self.__set_keyring_pass(str(user_id), password)
        check_pass = self.__get_keyring_pass(str(user_id))
        return ModelAddChangeResult(success=ResState.WIN if check_pass == password else ResState.FAIL)

    # ColumnElement[bool] = true() produces a filter which selects everything
    def get_users(self, query_filter: ColumnElement[bool] = true()) -> BulkResult[User]:
        try:
            with DB_Session(self.engine) as session:
                users = session.scalars(select(User).where(query_filter)).all()

            return BulkResult(success=ResState.WIN, items=users)
        except Exception as e:
            logger.error(e)
            return BulkResult(success=ResState.FAIL, errors=[e])


    def remove_user(self, name: str) -> ModelAddChangeResult[User]:
        user = self.__get_user(name)

        with DB_Session(self.engine) as session:
            session.delete(user)
            session.commit()

        return ModelAddChangeResult(success=ResState.WIN)

    def set_default_user(self, name: str) -> ModelAddChangeResult[User]:
        user = self.__get_user(name)
        try:
            with DB_Session(self.engine) as session:
                stmt = update(User).values({User.is_favorite: case((User.id==user.id, True), else_=False)})
                session.execute(stmt)
                session.commit()

            return ModelAddChangeResult(success=ResState.WIN)
        except Exception as e:
            session.rollback()
            logger.error(e)
            return ModelAddChangeResult(success=ResState.FAIL, errors=[e])

    # endregion

    # region Semester
    def get_semesters(self, query_filter: ColumnElement[bool] = true()) -> BulkResult[Semester]:
        user = self.__get_user()
        try:
            with DB_Session(self.engine) as session:
                semesters = session.scalars(select(Semester).where((Semester.user_id == user.id) & query_filter)).all()

            return BulkResult(success=ResState.WIN, items=semesters)
        except Exception as e:
            logger.error(e)
            return BulkResult(success=ResState.FAIL, errors=[e])

    # endregion

    # region Course
    def get_courses(self, query_filter: ColumnElement[bool] = true(), order_by = None, load_sem: bool = False) -> BulkResult[Course]:
        user = self.__get_user()
        try:
            with (DB_Session(self.engine) as session):
                stmt = select(Course).where((User.id == user.id) & query_filter).order_by(order_by)
                if load_sem:
                    stmt = stmt.options(selectinload(Course.semester))
                courses = session.scalars(stmt).all()

            return BulkResult(success=ResState.WIN, items=courses)
        except Exception as e:
            logger.error(e)
            return BulkResult(success=ResState.FAIL, errors=[e])

    def sync_courses(self):
        def __upsert_semester(semester: dict) -> ModelAddChangeResult[Semester]:
            with DB_Session(self.engine) as session:
                try:
                    sql_stmt = insert(Semester).values(
                        semester).on_conflict_do_nothing(
                        index_elements=["stud_id"],
                    ).returning(Semester)
                    session.execute(sql_stmt)
                    session.commit()
                    logger.info(
                        f"Successfully inserted/updated 1 semester"
                    )
                    return ModelAddChangeResult(success=ResState.WIN)

                except Exception as e:
                    session.rollback()
                    logger.error(e)
                    return ModelAddChangeResult(success=ResState.FAIL, errors=[e])

        def __upsert_courses(courses: list[dict]) -> BulkResult[Course]:
            with (DB_Session(self.engine) as session):
                try:
                    sql_stmt = insert(Course).values(courses)
                    sql_stmt = sql_stmt.on_conflict_do_update(
                        index_elements=["user_id", "stud_id"],
                        set_=dict(
                            name=sql_stmt.excluded.name,
                            semester_id=sql_stmt.excluded.semester_id,
                        )
                    )
                    session.execute(sql_stmt)
                    session.commit()
                    logger.info(
                        f"Successfully inserted/updated {len(courses)} courses"
                    )
                    return BulkResult(success=ResState.WIN)

                except Exception as e:
                    session.rollback()
                    logger.error(e)
                    logger.error(e.args)
                    return BulkResult(success=ResState.FAIL, errors=[e])

        user = self.__get_user()
        with WebSessionManager(user, self.__get_keyring_pass(str(user.id))) as session:
            nav = ApiNavigator(session)
            nav.get_course_list_for_user(
                get_db_semesters=self.get_semesters,
                upsert_semester=__upsert_semester,
                upsert_courses=__upsert_courses,
            )
    # endregion

    # region File
    def get_courses_by_directory(self, directory: str) -> BulkResult[Course]:
        user = self.__get_user()

        # if directory equals syncdir return all courses of user
        if user.sync_dir == directory:
            with DB_Session(self.engine) as session:
                courses = session.scalars(select(Course).where(User.id == user.id)).all()

            return BulkResult(success=ResState.WIN, items=courses)

        elif not path.commonpath([user.sync_dir, directory]) == user.sync_dir:
            raise NoCoursesInDirectoryError()


        # something like /.../syncdir/semester0/course1 ==> ["course1", "semester0"]
        directories: list[str] = directory.removeprefix(user.sync_dir + path.sep).split(path.sep)
        directories.reverse()
        with DB_Session(self.engine) as session:
            courses: Sequence[Course] = session.scalars(select(Course).where(Course.user_id == user.id)).all()
            semesters: Sequence[Semester] = session.scalars(select(Semester).where(Semester.user_id == user.id)).all()

        for i in directories:
            # first try to find a matching course
            for c in courses:
                if sanitize_filename(c.name, replacement_text="_") == i or (sanitize_filename(c.display_name, replacement_text="_") == i) if c.display_name else False:
                    return BulkResult(success=ResState.WIN, items=[c])

            # if no matching course is found try a semester
            for semester in semesters:
                if sanitize_filename(semester.name, replacement_text="_") == i:
                    with DB_Session(self.engine) as session:
                        selected_courses = session.scalars(select(Course).where(Course.semester_id == semester.id)).all()
                    return BulkResult(success=ResState.WIN, items=selected_courses)

        return BulkResult(success=ResState.FAIL)



    def sync_files(self, courses: Sequence[Course] | None = None, semesters: Sequence[Semester] | None = None,
                   on_course_progress: Callable[[Progress[Course]], None] | None = None,
                   on_file_progress: Callable[[Progress[File]], None] | None = None,
                   pre_gen_dirs: bool = False,
                   ) -> BulkResult[File]:
        def __pre_update_files(files: list[dict]) -> BulkResult[File]:
            with DB_Session(self.engine, expire_on_commit=False) as session:
                try:
                    sql_stmt = insert(File)
                    sql_stmt = (
                        sql_stmt
                        .values(files)
                        .on_conflict_do_update(
                            index_elements=["course_id", "stud_id"],
                            set_={
                                "name": sql_stmt.excluded.name,
                                "subdir": sql_stmt.excluded.subdir,
                                "chdate": sql_stmt.excluded.chdate,
                                "download_url": sql_stmt.excluded.download_url,
                            }
                        )
                        .returning(File)
                        .options(
                            selectinload(File.course).selectinload(Course.user),
                            selectinload(File.course).selectinload(Course.semester),
                        )
                    )
                    res_files = session.scalars(sql_stmt, execution_options={"populate_existing": True}).all()
                    session.commit()

                    return BulkResult(success=ResState.WIN, items=res_files)

                except Exception as e:
                    session.rollback()
                    logger.error(e)
                    raise Exception("File insertion failed!", e)

        def __mark_downloaded_file(file: File) -> ModelAddChangeResult[File]:

            with DB_Session(self.engine) as session:
                file = session.merge(file)
                file.last_download_dt = file.chdate
                session.commit()
                return ModelAddChangeResult(success=ResState.WIN, item=file)


        user = self.__get_user()
        if not courses:
            if not semesters:
                semesters = [self.__get_current_semester()]
            semester_ids = [semester.id for semester in semesters]
            with DB_Session(self.engine) as session:
                courses = session.scalars(select(Course).where(Course.semester_id.in_(semester_ids))).all()

        with WebSessionManager(user, self.__get_keyring_pass(str(user.id))) as session:
            nav = ApiNavigator(session)
            for c in courses:
                if on_course_progress:
                    on_course_progress(Progress(True, c))
                nav.sync_files_by_course(c,
                                         on_file_progress=on_file_progress,
                                         files_pre_update=__pre_update_files,
                                         file_mark_downloaded=__mark_downloaded_file,
                                         pre_gen_dirs=pre_gen_dirs)

        return BulkResult(success=ResState.WIN)
    # endregion