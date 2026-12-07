
# 0002. Google Classroom API grade writing

Date: 2026-12-07
Status: accepted

## Context

Step 7 requires verifying that GradeMate can create assignments,
retrieve student submissions, write grades, and return graded
submissions through the Google Classroom API.

The main technical risk is whether the configured OAuth scopes
and Google Cloud project permissions allow grade writing and
submission return without PERMISSION_DENIED errors.

## Decision

Use the existing Google Classroom API integration and instructor
OAuth credentials to write and return grades for assignments
created by GradeMate.

A manual integration test was implemented in
`scripts/grade_write_test.py` using a dedicated test course.

The following operations were successfully verified:

- Creating and publishing an assignment through the API.
- Retrieving two student submissions with Python attachments.
- Updating draftGrade and assignedGrade using PATCH.
- Returning both graded submissions through the API.
- Retrieving the updated submission states after return.
- Confirming grade visibility in both student accounts.

### Test results

| Operation | Result |
| --- | --- |
| Instructor authentication | Passed |
| Assignment creation | Passed |
| Submission retrieval | Passed (2/2) |
| Grade writing (PATCH) | Passed (2/2) |
| Submission return | Passed (2/2) |
| Final submission state | RETURNED (2/2) |
| PERMISSION_DENIED errors | None |
| Student-side grade visibility | Passed (2/2) |

Two test grades, 85/100 and 90/100, were successfully written
and returned. Both students confirmed that their returned
grades were visible in Google Classroom.

The existing OAuth scopes were sufficient for all tested API
operations. No additional scopes were required.

All technical acceptance criteria for Step 7 have been met.
The grade-writing integration can proceed using the existing
Google Classroom API configuration.

## Alternatives

- Manual grade entry through Google Classroom: rejected as the
  primary approach because it does not satisfy the required
  GradeMate integration workflow.
- Additional OAuth scopes: unnecessary because the existing
  configuration supported all tested operations.

## AI assistance

ChatGPT was used to assist with the manual integration test script,
API operation implementation, debugging, safety checks, and
documentation.

The integration tests were executed manually against the real
Google Classroom test course, and the API responses were reviewed
by the developer. Student-side grade visibility was confirmed
by both participating students.
