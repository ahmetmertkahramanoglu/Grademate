
"""Manual Google Classroom API grade-writing test for Step 7."""

from google.auth.transport.requests import Request
from sqlalchemy import select

from grademate.config import load_settings
from grademate.db import make_engine, make_session_factory
from grademate.gateways.classroom import create_classroom_client
from grademate.models.domain import Role, User
from grademate.services.token_storage import (
    load_credentials,
    save_credentials,
)

TEST_COURSE_NAME = "GradeMate Test Course"
TEST_COURSE_SECTION = "Team 5"


def get_test_client(user_id: int, course_id: str):
    """Connect using instructor credentials and verify the test course."""
    settings = load_settings()
    engine = make_engine(settings.database_url)

    try:
        factory = make_session_factory(engine)

        with factory() as session:
            user = session.scalar(
                select(User).where(User.id == user_id)
            )

            if user is None or user.role != Role.INSTRUCTOR:
                raise PermissionError("An instructor account is required.")

    finally:
        engine.dispose()

    credentials = load_credentials(user_id)

    if credentials is None:
        raise ValueError("Google credentials not found. Sign in again.")

    if not credentials.valid:
        if not credentials.refresh_token:
            raise ValueError("Google session expired. Sign in again.")

        credentials.refresh(Request())
        save_credentials(user_id, credentials)

    classroom = create_classroom_client(credentials)

    course = classroom.courses().get(
        id=course_id,
    ).execute()

    if (
        course.get("name") != TEST_COURSE_NAME
        or course.get("section") != TEST_COURSE_SECTION
        or course.get("courseState") != "ACTIVE"
    ):
        raise ValueError("Only the active GradeMate test course is allowed.")

    classroom.courses().teachers().get(
        courseId=course_id,
        userId="me",
    ).execute()

    save_credentials(user_id, credentials)

    return classroom


def create_test_assignment(classroom, course_id: str) -> dict:
    """Create a published assignment for the grade-writing test."""
    assignment = {
        "title": "GradeMate - Step 7 API Grade Write Test",
        "description": (
            "Test assignment for GradeMate API integration. "
            "Submit a simple Python (.py) file."
        ),
        "workType": "ASSIGNMENT",
        "state": "PUBLISHED",
        "maxPoints": 100,
    }

    return classroom.courses().courseWork().create(
        courseId=course_id,
        body=assignment,
    ).execute()


def list_submissions(
    classroom,
    course_id: str,
    assignment_id: str,
) -> list[dict]:
    """Retrieve all student submissions for the test assignment."""
    submissions = []
    page_token = None

    while True:
        response = classroom.courses().courseWork().studentSubmissions().list(
            courseId=course_id,
            courseWorkId=assignment_id,
            pageToken=page_token,
        ).execute()

        submissions.extend(
            response.get("studentSubmissions", [])
        )

        page_token = response.get("nextPageToken")

        if not page_token:
            break

    return submissions


def patch_submission_grade(
    classroom,
    course_id: str,
    assignment_id: str,
    submission_id: str,
    grade: float,
) -> dict:
    """Write draft and assigned grades to a test submission."""
    assignment = classroom.courses().courseWork().get(
        courseId=course_id,
        id=assignment_id,
    ).execute()

    if (
        assignment.get("title")
        != "GradeMate - Step 7 API Grade Write Test"
        or not assignment.get("associatedWithDeveloper")
    ):
        raise ValueError("Only the API-created test assignment is allowed.")

    if not 0 <= grade <= assignment.get("maxPoints", 0):
        raise ValueError("Grade is outside the allowed range.")

    submissions = classroom.courses().courseWork().studentSubmissions()

    submission = submissions.get(
        courseId=course_id,
        courseWorkId=assignment_id,
        id=submission_id,
    ).execute()

    if submission.get("state") != "TURNED_IN":
        raise ValueError("Only turned-in submissions can be graded.")

    return submissions.patch(
        courseId=course_id,
        courseWorkId=assignment_id,
        id=submission_id,
        updateMask="draftGrade,assignedGrade",
        body={
            "draftGrade": grade,
            "assignedGrade": grade,
        },
    ).execute()



def return_submission(
    classroom,
    course_id: str,
    assignment_id: str,
    submission_id: str,
) -> dict:
    """Return a graded test submission to the student."""
    if (
        course_id != "902417779326"
        or assignment_id != "902564365699"
    ):
        raise ValueError("Only the designated test assignment is allowed.")

    assignment = classroom.courses().courseWork().get(
        courseId=course_id,
        id=assignment_id,
    ).execute()

    if (
        assignment.get("title")
        != "GradeMate - Step 7 API Grade Write Test"
        or not assignment.get("associatedWithDeveloper")
    ):
        raise ValueError("Only the API-created test assignment is allowed.")

    submissions = classroom.courses().courseWork().studentSubmissions()

    submission = submissions.get(
        courseId=course_id,
        courseWorkId=assignment_id,
        id=submission_id,
    ).execute()

    if submission.get("state") != "TURNED_IN":
        raise ValueError("Only turned-in submissions can be returned.")

    if submission.get("assignedGrade") is None:
        raise ValueError("An assigned grade is required before returning.")

    submissions.return_(
        courseId=course_id,
        courseWorkId=assignment_id,
        id=submission_id,
        body={},
    ).execute()

    return submissions.get(
        courseId=course_id,
        courseWorkId=assignment_id,
        id=submission_id,
    ).execute()






def main() -> None:
    """Run the Google Classroom API grade-writing test."""
    user_id = int(input("Instructor user ID: "))
    course_id = input("Test course ID: ").strip()

    classroom = get_test_client(user_id, course_id)

    print("Google Classroom connection successful.")
    print("Test course verified.")
    print("Instructor access verified.")

    print("\n1. Create test assignment")
    print("2. List student submissions")
    print("3. Write submission grade")
    print("4. Return graded submission")

    choice = input("Select operation: ").strip()

    if choice == "1":
        confirmation = input(
            "Create a published test assignment? (yes/no): "
        ).strip().lower()

        if confirmation != "yes":
            print("Assignment creation cancelled.")
            return

        assignment = create_test_assignment(classroom, course_id)

        print("Test assignment created successfully.")
        print(f"Assignment ID: {assignment['id']}")
        print(f"Title: {assignment['title']}")
        print(f"State: {assignment['state']}")
        print(f"Classroom link: {assignment.get('alternateLink', '')}")

    elif choice == "2":
        assignment_id = input("Assignment ID: ").strip()

        submissions = list_submissions(
            classroom,
            course_id,
            assignment_id,
        )

        print(f"\nTotal submissions: {len(submissions)}")

        for submission in submissions:
            print("\n--------------------")
            print(f"Submission ID: {submission['id']}")
            print(f"Student ID: {submission['userId']}")
            print(f"State: {submission['state']}")
            print(f"Draft grade: {submission.get('draftGrade', 'Not graded')}")
            print(f"Assigned grade: {submission.get('assignedGrade', 'Not graded')}")

            attachments = submission.get(
                "assignmentSubmission", {}
            ).get("attachments", [])

            for attachment in attachments:
                drive_file = attachment.get("driveFile", {})
                print(f"File: {drive_file.get('title', 'Unknown')}")

    elif choice == "3":
        assignment_id = input("Assignment ID: ").strip()

        if (
            course_id != "902417779326"
            or assignment_id != "902564365699"
        ):
            print("Only the designated test assignment is allowed.")
            return

        submission_id = input("Submission ID: ").strip()
        grade = float(input("Grade: "))

        print(f"Submission ID: {submission_id}")
        print(f"Grade to write: {grade}")

        confirmation = input(
            "Confirm grade update? (yes/no): "
        ).strip().lower()

        if confirmation != "yes":
            print("Grade update cancelled.")
            return

        submission = patch_submission_grade(
            classroom,
            course_id,
            assignment_id,
            submission_id,
            grade,
        )

        print("Grade updated successfully.")
        print(f"Submission ID: {submission['id']}")
        print(f"Draft grade: {submission.get('draftGrade')}")
        print(f"Assigned grade: {submission.get('assignedGrade')}")
        print(f"State: {submission['state']}")

    elif choice == "4":
        assignment_id = input("Assignment ID: ").strip()
        submission_id = input("Submission ID: ").strip()

        print(f"Submission ID: {submission_id}")

        confirmation = input(
            "Confirm submission return? (yes/no): "
        ).strip().lower()

        if confirmation != "yes":
            print("Submission return cancelled.")
            return

        submission = return_submission(
            classroom,
            course_id,
            assignment_id,
            submission_id,
        )

        print("Submission returned successfully.")
        print(f"Submission ID: {submission['id']}")
        print(f"Draft grade: {submission.get('draftGrade')}")
        print(f"Assigned grade: {submission.get('assignedGrade')}")
        print(f"State: {submission['state']}")

    else:
        print("Invalid operation.")


if __name__ == "__main__":
    main()
