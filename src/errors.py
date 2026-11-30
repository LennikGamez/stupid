from argparse import Namespace


class NoUserFoundError(Exception):
    def __init__(self):
        super().__init__("did not get a user and no favorite user specified")

class NoSemestersFoundError(Exception):
    def __init__(self):
        super().__init__("did not get a semester and no semesters specified")

class NoCoursesInDirectoryError(Exception):
    def __init__(self):
        super().__init__("no stupid course was found in the given directory")